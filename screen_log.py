"""The install log on the printer's touchscreen, for the long installs.

The T1's kernel has no framebuffer console, so the log is drawn on
/dev/fb0 here: a title bar and the newest lines of the log, in a 6x12
bitmap font (80 columns by 21 lines on the T1's 480x272 screen). The
screen's own program (FLSun's TUI or HelixScreen) is stopped while the
log is up and started again afterwards, by the HelixScreen hook's screen
functions, which handle both.

The font is the ASCII part of Terminus 6x12 (Lat15-Terminus12x6.psf),
Copyright (C) 2020 Dimitar Toshkov Zhekov, SIL Open Font License 1.1.
"""

import base64
import collections
import fcntl
import os
import re
import struct
import threading
import time

FB = "/dev/fb0"
FBIOGET_VSCREENINFO = 0x4600
CHAR_W, CHAR_H = 6, 12
FIRST_CHAR = 0x20
# Terminus 6x12, characters 0x20 to 0x7e: 12 rows of one byte each, the
# leftmost pixel in the top bit.
GLYPHS = base64.b64decode(
    "AAAAAAAAAAAAAAAAAAAgICAgIAAgIAAAAFBQUAAAAAAAAAAAAABQUPhQUPhQUAAAAAAgcKig"
    "cCiocCAAAABIqFAQIChUSAAAAAAgUFAgaJCQaAAAACAgIAAAAAAAAAAAAAAQIEBAQEAgEAAA"
    "AABAIBAQEBAgQAAAAAAAAFAg+CBQAAAAAAAAACAg+CAgAAAAAAAAAAAAAAAgIEAAAAAAAAAA"
    "+AAAAAAAAAAAAAAAAAAgIAAAAAAICBAQICBAQAAAAABwiJioyIiIcAAAAAAgYCAgICAgcAAA"
    "AABwiIgIECBA+AAAAABwiAgwCAiIcAAAAAAIGChIiPgICAAAAAD4gIDwCAiIcAAAAABwgIDw"
    "iIiIcAAAAAD4CAgQECAgIAAAAABwiIhwiIiIcAAAAABwiIiIeAgIcAAAAAAAACAgAAAgIAAA"
    "AAAAACAgAAAgIEAAAAAACBAgQCAQCAAAAAAAAPgAAPgAAAAAAAAAQCAQCBAgQAAAAABwiIgQ"
    "IAAgIAAAAABwiJioqJiAeAAAAABwiIiI+IiIiAAAAADwiIjwiIiI8AAAAABwiICAgICIcAAA"
    "AADgkIiIiIiQ4AAAAAD4gIDwgICA+AAAAAD4gIDwgICAgAAAAABwiICAuIiIcAAAAACIiIj4"
    "iIiIiAAAAABwICAgICAgcAAAAAA4EBAQEJCQYAAAAACIkKDAwKCQiAAAAACAgICAgICA+AAA"
    "AACI2KioiIiIiAAAAACIiMiomIiIiAAAAABwiIiIiIiIcAAAAADwiIiI8ICAgAAAAABwiIiI"
    "iIiocAgAAADwiIiI8KCQiAAAAABwiIBwCAiIcAAAAAD4ICAgICAgIAAAAACIiIiIiIiIcAAA"
    "AACIiIhQUFAgIAAAAACIiIiIqKjYiAAAAACIiFAgIFCIiAAAAACIiFBQICAgIAAAAAD4CBAg"
    "QICA+AAAAABwQEBAQEBAcAAAAABAQCAgEBAICAAAAABwEBAQEBAQcAAAACBQiAAAAAAAAAAA"
    "AAAAAAAAAAAAAPgAQCAAAAAAAAAAAAAAAAAAAHAIeIiIeAAAAACAgPCIiIiI8AAAAAAAAHCI"
    "gICIcAAAAAAICHiIiIiIeAAAAAAAAHCI+ICAeAAAAAAYIHAgICAgIAAAAAAAAHiIiIiIeAhw"
    "AACAgPCIiIiIiAAAACAgAGAgICAgcAAAAAgIABgICAgICEgwAABAQEhQYGBQSAAAAABgICAg"
    "ICAgcAAAAAAAAPCoqKioqAAAAAAAAPCIiIiIiAAAAAAAAHCIiIiIcAAAAAAAAPCIiIiI8ICA"
    "AAAAAHiIiIiIeAgIAAAAALjAgICAgAAAAAAAAHiAcAgI8AAAAAAgIHAgICAgGAAAAAAAAIiI"
    "iIiIeAAAAAAAAIiIUFAgIAAAAAAAAIiIqKiocAAAAAAAAIhQICBQiAAAAAAAAIiIiIiIeAhw"
    "AAAAAPgQIECA+AAAAAAYICBAICAgGAAAAAAgICAgICAgIAAAAABgEBAIEBAQYAAAAAAAAABI"
    "qJAAAAAA")

BACKGROUND = (16, 16, 24)
TEXT = (210, 210, 210)
TITLE_BAR = (40, 90, 160)
TITLE_TEXT = (255, 255, 255)
ERROR_TEXT = (255, 110, 100)
DONE_TEXT = (120, 220, 120)
# Redraws at most this often while lines come in.
INTERVAL = 0.25
# There while the log is up, with this process's ID: the status page of an
# upgrade (screen_status.py) leaves the screen to the log meanwhile.
MARKER = "/run/deltakit-screen/install-log"


# Lines shown in red: a failure, not a line that only mentions one ("FLSun's
# /etc/monitor has a syntax error" is the updater fixing it, "the last check
# failed or had the wrong time" is it checking again).
_ERROR_START = re.compile(r"^\s*(error|fatal|warning|traceback|could not|couldn't)\b", re.I)
_ERROR_IN = re.compile(r"\berror:|\bfailed\s*([:;(]|$)|was not installed|\brejected\b", re.I)
_APT_ERROR = re.compile(r"^\s*E: ")


def _is_error(line):
    return bool(_ERROR_START.search(line) or _ERROR_IN.search(line)
                or _APT_ERROR.search(line))


class Framebuffer:
    """Just enough of /dev/fb0: its size, its pixel layout and whole-frame
    writes."""

    def __init__(self, path=FB):
        self.fd = os.open(path, os.O_RDWR)
        info = fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, bytes(160))
        v = struct.unpack("40I", info)
        self.width, self.height = v[0], v[1]
        self.yoffset = v[5]
        self.bpp = v[6]
        # (offset, length) of red, green and blue in a pixel.
        self.fields = ((v[8], v[9]), (v[11], v[12]), (v[14], v[15]))
        if self.bpp not in (16, 32):
            os.close(self.fd)
            raise OSError("%d bits per pixel is not supported" % self.bpp)
        self.bytes_pp = self.bpp // 8
        stride = self.width * self.bytes_pp
        name = os.path.basename(path)
        try:
            with open("/sys/class/graphics/%s/stride" % name) as f:
                stride = int(f.read()) or stride
        except (OSError, ValueError):
            pass
        self.stride = stride

    def pixel(self, rgb):
        value = 0
        for c, (offset, length) in zip(rgb, self.fields):
            value |= (c >> (8 - length)) << offset
        if self.bytes_pp == 4:
            value |= 0xff000000 & ~self._rgb_mask()  # opaque alpha, if any
            return struct.pack("<I", value & 0xffffffff)
        return struct.pack("<H", value & 0xffff)

    def _rgb_mask(self):
        mask = 0
        for offset, length in self.fields:
            mask |= ((1 << length) - 1) << offset
        return mask

    def write(self, frame):
        os.pwrite(self.fd, frame, self.yoffset * self.stride)

    def close(self):
        os.close(self.fd)


class Painter:
    """Turns lines of text into a frame for a Framebuffer."""

    def __init__(self, fb):
        self.fb = fb
        self.cols = fb.width // CHAR_W
        self.rows = fb.height // CHAR_H
        self.pad = fb.stride - fb.width * fb.bytes_pp
        self._rows = {}  # (fg, bg) -> per-character pixel rows

    def _glyph_rows(self, fg, bg):
        key = (fg, bg)
        if key not in self._rows:
            on, off = self.fb.pixel(fg), self.fb.pixel(bg)
            table = []
            for i in range(len(GLYPHS) // CHAR_H):
                g = GLYPHS[i * CHAR_H:(i + 1) * CHAR_H]
                table.append([b"".join(on if b & (0x80 >> x) else off
                                       for x in range(CHAR_W))
                              for b in g])
            self._rows[key] = table
        return self._rows[key]

    def text_row(self, text, fg, bg):
        """The CHAR_H pixel rows of one line of text, padded to the width."""
        table = self._glyph_rows(fg, bg)
        text = text[:self.cols].ljust(self.cols)
        idx = [(ord(c) if FIRST_CHAR <= ord(c) < 0x7f else ord("?"))
               - FIRST_CHAR for c in text]
        right = self.fb.width - self.cols * CHAR_W
        fill = self.fb.pixel(bg) * right + bytes(self.pad)
        return b"".join(b"".join(table[i][r] for i in idx) + fill
                        for r in range(CHAR_H))

    def frame(self, title, lines):
        """title on a bar at the top, then lines (text, color) below."""
        out = [self.text_row(" " + title, TITLE_TEXT, TITLE_BAR)]
        body = lines[-(self.rows - 1):]
        for text, color in body:
            out.append(self.text_row(text, color, BACKGROUND))
        for _ in range(self.rows - 1 - len(body)):
            out.append(self.text_row("", TEXT, BACKGROUND))
        left = self.fb.height - self.rows * CHAR_H
        if left:
            out.append((self.fb.pixel(BACKGROUND) * self.fb.width
                        + bytes(self.pad)) * left)
        return b"".join(out)


class ScreenLog:
    """Shows log lines on the screen between start() and stop(). Drawing
    happens on a thread, so a burst of lines (apt, git) costs one redraw.
    Never raises: a screen that can't be drawn on leaves the install alone."""

    def __init__(self, title, log, stop_screen, start_screen):
        self.title = title
        self._log = log
        self._stop_screen = stop_screen
        self._start_screen = start_screen
        self._fb = None
        self._painter = None
        self._lines = collections.deque(maxlen=200)
        self._dirty = threading.Event()
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    @property
    def active(self):
        return self._thread is not None

    def start(self):
        try:
            fb = Framebuffer()
        except OSError as e:
            self._log("Install log not shown on the screen: %s" % e)
            return False
        try:
            self._stop_screen()
        except Exception as e:  # the hook's own failure, logged; carry on
            self._log("Install log not shown on the screen: could not stop "
                      "the screen: %s" % e)
            fb.close()
            return False
        self._fb = fb
        self._painter = Painter(fb)
        try:
            os.makedirs(os.path.dirname(MARKER), exist_ok=True)
            with open(MARKER, "w") as f:
                f.write(str(os.getpid()))
        except OSError:
            pass
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._dirty.set()
        return True

    def add(self, msg):
        if not self.active:
            return
        cols = self._painter.cols
        color = ERROR_TEXT if _is_error(msg) else TEXT
        if msg.startswith("  | "):
            msg = "  " + msg[4:]
        msg = msg.replace("\t", "    ")
        with self._lock:
            while True:
                self._lines.append((msg[:cols], color))
                msg = msg[cols:]
                if not msg:
                    break
                msg = "    " + msg  # continued lines are indented
        self._dirty.set()

    def stop(self, final=None, ok=True):
        """Shows final for a moment, then gives the screen back."""
        if not self.active:
            return
        if final:
            with self._lock:
                self._lines.append(("", TEXT))
                self._lines.append((final, DONE_TEXT if ok else ERROR_TEXT))
            self._dirty.set()
            time.sleep(3 if ok else 10)
        self._done.set()
        self._dirty.set()
        self._thread.join(5)
        self._thread = None
        self._fb.close()
        self._fb = None
        try:
            os.remove(MARKER)
        except OSError:
            pass
        try:
            self._start_screen()
        except Exception as e:
            self._log("Could not start the screen again: %s" % e)

    def _run(self):
        while not self._done.is_set():
            self._dirty.wait()
            if self._done.is_set():
                break
            self._dirty.clear()
            with self._lock:
                lines = list(self._lines)
            try:
                self._fb.write(self._painter.frame(self.title, lines))
            except OSError:
                return
            time.sleep(INTERVAL)
