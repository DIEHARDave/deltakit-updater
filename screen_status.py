#!/usr/bin/env python3
"""What a DeltaKit upgrade is doing, on the printer's touchscreen.

While DeltaKit changes the printer's system (the mainboard firmware update,
a switch between FLSun's Klipper and DeltaKit Klipper), the touchscreen
shows a status page in place of the screen app (FLSun's or HelixScreen):

- the top bar: what is being upgraded, and IN PROGRESS, ACTION NEEDED,
  WAITING, DONE or STOPPED;
- which Klipper and which mainboard firmware the printer has right now,
  DeltaKit's or FLSun's stock;
- the step, its progress, what the person at the printer has to do, and
  the newest lines of its output.

The page holds the screen (the screen app stays stopped) while a step runs
or while the printer needs something done to it, such as a power cycle.
Between steps it allows going back: a tap on the screen brings the screen
app back.

The pieces:

- Status: the writer, for the program doing the upgrade (as root). It
  writes /run/deltakit-screen/status.json and starts deltakit-screen.service.
  A page that belongs to a running program goes when the program ends
  without clearing it: the page then says the upgrade stopped.
- serve(): deltakit-screen.service. Draws the page, keeps the screen app
  stopped while the page is up and starts it again when the page goes:
  cleared by the writer, expired, or tapped away when it allows that.
- Boot hooks: /etc/deltakit-screen.d/<name>.json, {"run": [command, ...]},
  left by an upgrade that isn't finished. At every start
  deltakit-screen-boot.service runs them, and each one puts up the page for
  its upgrade (mcu_update.py's "screen" command does), so a printer that is
  switched off halfway still says so when it comes back.

  sudo python3 screen_status.py show --title T --heading H [--big L] [--line L]
                                 [--tone busy|action|wait|ok|error]
                                 [--no-hold] [--pid PID] [--expires SECONDS]
  sudo python3 screen_status.py clear [--title T]
  sudo python3 screen_status.py hook-add NAME -- COMMAND [ARGS...]
  sudo python3 screen_status.py hook-remove NAME
  python3 screen_status.py serve | boot          (the services)

T1 only, like the install log (screen_log.py): the HelixScreen hook knows
how to stop and start the T1's screen apps. Not while FLSun's
monitor.service runs, which would start its screen again over the page.
Python 3.7 (FLSun's system Python) and the standard library only.
"""

import argparse
import fcntl
import itertools
import glob
import json
import os
import re
import select
import struct
import subprocess
import sys
import threading
import time

STARTED = time.time()
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import screen_log  # noqa: E402  the font and the framebuffer

RUN_DIR = "/run/deltakit-screen"
STATUS_FILE = RUN_DIR + "/status.json"
DISMISSED_FILE = RUN_DIR + "/dismissed"
# The ID of the page the service last put up, or decided not to show.
DRAWN_FILE = RUN_DIR + "/drawn"
HOOK_DIR = "/etc/deltakit-screen.d"
SERVICE = "deltakit-screen.service"
MOONRAKER = "http://127.0.0.1:7125"
# What DeltaKit Klipper leaves behind: the systemd drop-in that runs it in
# place of FLSun's Klipper, and the mainboard firmware it last saw.
DELTAKIT_DROPIN = \
    "/etc/systemd/system/klipper.service.d/flsun_klipper_upstream.conf"
MCU_VERSION_FILE = "/home/pi/printer_data/flsun_klipper_mcu_version"
# FLSun's Klipper (its 2022 fork) reports v0.10.0-...; DeltaKit Klipper is
# upstream v0.13 or later.
STOCK_KLIPPER_PREFIX = "v0.10."
# FLSun's own mainboard firmware: the T1 Pro's, and the regular T1's.
STOCK_MCU = ("v0.10.0-439-gdfa5afdf",)
STOCK_MCU_PREFIX = "v1.0.6.3"

# Seconds: the log lines a writer keeps, how often it writes them, how often
# the page and the facts on it are refreshed, how long a new page ignores
# taps, and how long a boot hook may run.
LOG_KEEP = 40
WRITE_INTERVAL = 0.3
REDRAW_INTERVAL = 0.2
FACTS_INTERVAL = 5
SCREEN_CHECK_INTERVAL = 2
TAP_GRACE = 1.5
HOOK_TIMEOUT = 900
# How long show() waits for a page that holds the screen to be up, before
# what it announces starts (Klipper stopping, say, takes the CPU).
DRAWN_WAIT = 15

BACKGROUND = screen_log.BACKGROUND
TEXT = screen_log.TEXT
WHITE = (255, 255, 255)
DIM = (150, 150, 165)
HEADING = (255, 236, 170)
BIG = (255, 255, 255)
ERROR_TEXT = screen_log.ERROR_TEXT
PROGRESS_BACK = (50, 50, 64)
PROGRESS_FILL = (70, 160, 230)
FOOTER = (52, 52, 76)
# The top bar's color and word, by tone.
TONES = {
    "busy": ((176, 112, 16), "IN PROGRESS"),
    "action": ((196, 66, 30), "ACTION NEEDED"),
    "wait": ((40, 90, 160), "WAITING"),
    "ok": ((34, 128, 68), "DONE"),
    "error": ((165, 36, 36), "STOPPED"),
}
# The fact chips: DeltaKit's, FLSun's stock, or not known.
CHIP_COLORS = {"deltakit": (16, 112, 124), "stock": (104, 104, 112),
               "unknown": (56, 56, 64)}

TAP_ANYWHERE = "Tap the screen to go back to the printer screen"
DONT_SWITCH_OFF = "Don't switch the printer off while this runs"


def _log(msg):
    print(msg, flush=True)


_ids = itertools.count(1)


def new_id(pid=None):
    """A page's ID: its program, the time and a count, so two pages are never
    taken for one."""
    return "%d.%d.%d" % (pid or os.getpid(), int(time.time() * 1000),
                         next(_ids))


# --- The writer -------------------------------------------------------------

class Status:
    """The page for one upgrade, written by the program that does it. Never
    raises: without root, or on an older Updater without the service, the
    upgrade goes on without a page."""

    def __init__(self, title):
        self.title = title
        self._page = None
        self._log = []
        self._last_write = 0.0
        self._timer = None
        self._lock = threading.Lock()

    def show(self, heading, big=(), lines=(), progress=None, tone="busy",
             hold=True, footer=None, keep=False, expires=None, log=False):
        """A new page. hold: the screen app stays stopped while it is up;
        otherwise a tap gives the screen back. keep: the page stays after
        this program ends (a power cycle to do). expires: seconds until it
        goes by itself. log: keep the log lines of the page before. A page
        that holds the screen is up when this returns (or DRAWN_WAIT has
        passed), so the step it announces starts after it."""
        with self._lock:
            if not log:
                self._log = []
            self._page = {
                "id": new_id(),
                "title": self.title, "heading": heading,
                "big": list(big), "lines": list(lines),
                "progress": progress, "tone": tone, "hold": bool(hold),
                "footer": footer,
                "pid": None if keep else os.getpid(),
                "expires": time.time() + expires if expires else None,
            }
            self._write()
            page_id = self._page["id"]
        _start_service()
        if hold:
            wait_drawn(page_id, DRAWN_WAIT)

    def progress(self, value):
        """value from 0 to 1, or None."""
        with self._lock:
            if self._page is not None:
                self._page["progress"] = value
                self._write_soon()

    def log(self, line):
        line = screen_log_clean(line)
        with self._lock:
            if self._page is None:
                return
            self._log.append(line)
            del self._log[:-LOG_KEEP]
            self._write_soon()

    def flush(self):
        with self._lock:
            if self._page is not None:
                self._write()

    def clear(self):
        """Takes this program's page down (the screen app comes back)."""
        with self._lock:
            page, self._page = self._page, None
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if page is not None:
                current = read_status()
                if current is not None and current.get("id") == page["id"]:
                    _remove(STATUS_FILE)

    def _write_soon(self):
        if time.time() - self._last_write >= WRITE_INTERVAL:
            self._write()
        elif self._timer is None:
            self._timer = threading.Timer(WRITE_INTERVAL, self.flush)
            self._timer.daemon = True
            self._timer.start()

    def _write(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._last_write = time.time()
        page = dict(self._page, log=list(self._log), time=self._last_write)
        try:
            write_status(page)
        except OSError:
            pass


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def screen_log_clean(line):
    """A line without terminal colors or tabs."""
    return ANSI.sub("", str(line)).replace("\t", "    ").rstrip()


def write_status(page):
    os.makedirs(RUN_DIR, exist_ok=True)
    tmp = STATUS_FILE + ".%d.tmp" % os.getpid()
    with open(tmp, "w") as f:
        json.dump(page, f)
    os.replace(tmp, STATUS_FILE)


def read_status():
    try:
        with open(STATUS_FILE) as f:
            page = json.load(f)
        return page if isinstance(page, dict) else None
    except (OSError, ValueError):
        return None


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def wait_drawn(page_id, timeout):
    """Waits until the service has put up the page page_id, or decided not to
    show it. Only as root (where the service is started)."""
    if os.geteuid() != 0:
        return
    end = time.time() + timeout
    while time.time() < end:
        try:
            with open(DRAWN_FILE) as f:
                if f.read().strip() == page_id:
                    return
        except OSError:
            pass
        time.sleep(0.2)


def mark_drawn(page):
    """The service has put up page, or decided not to show it."""
    if page is None:
        return
    try:
        with open(DRAWN_FILE, "w") as f:
            f.write(page.get("id", ""))
    except OSError:
        pass


def _start_service():
    if os.geteuid() != 0:
        return
    try:
        subprocess.call(["systemctl", "start", "--no-block", SERVICE],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def _sync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def add_boot_hook(name, argv):
    """At every start until remove_boot_hook, run argv (which puts up the
    page for an unfinished upgrade). On the disk when this returns: the hook
    is usually written just before the page that says to switch the printer
    off, and the switch cuts the power at once (a new file not yet flushed
    comes back empty)."""
    try:
        os.makedirs(HOOK_DIR, exist_ok=True)
        path = os.path.join(HOOK_DIR, name + ".json")
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"run": list(argv)}, f)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
        _sync_dir(HOOK_DIR)
        return True
    except OSError:
        return False


def remove_boot_hook(name):
    _remove(os.path.join(HOOK_DIR, name + ".json"))
    _sync_dir(HOOK_DIR)


# --- What the printer runs --------------------------------------------------

def short_version(version):
    """A version as the chips show it: without the commit hash and "-dirty".
    v0.14.0-0-gc9559fa04 is the release v0.14.0, v0.10.0-439-gdfa5afdf
    v0.10.0-439."""
    version = re.sub(r"-dirty$", "", (version or "").strip())
    m = re.match(r"^(v[\d.]+)-(\d+)-g[0-9a-f]+(.*)$", version)
    if m:
        version = m.group(1) + ("" if m.group(2) == "0"
                                else "-" + m.group(2)) + m.group(3)
    return version[:24]


def is_stock_mcu(version):
    return version in STOCK_MCU or (version or "").startswith(STOCK_MCU_PREFIX)


def _moonraker(path, timeout=2):
    import urllib.request  # slow to import on the T1; only needed here
    with urllib.request.urlopen(MOONRAKER + path, timeout=timeout) as r:
        return json.load(r)["result"]


def system_facts(ask=True):
    """[(label, kind)] for the chips: which Klipper runs, and which mainboard
    firmware is on the board (kind: deltakit, stock or unknown). ask=False:
    only what the files say, without asking Moonraker (the first draw)."""
    deltakit = os.path.exists(DELTAKIT_DROPIN)
    klipper = mcu = None
    if ask:
        try:
            klipper = _moonraker("/printer/info").get("software_version")
        except Exception:
            pass
        try:
            mcu = _moonraker("/printer/objects/query?mcu=mcu_version")[
                "status"]["mcu"]["mcu_version"]
        except Exception:
            pass
    if not mcu and deltakit:
        try:
            with open(MCU_VERSION_FILE) as f:
                mcu = f.read().strip()
        except OSError:
            pass
    # The Klipper that runs, by the version it reports; while it doesn't
    # answer, the one that is set up (DeltaKit's systemd drop-in).
    if klipper:
        deltakit = not klipper.startswith(STOCK_KLIPPER_PREFIX)
    if deltakit:
        chips = [("Klipper: DeltaKit %s" % short_version(klipper)).rstrip(),
                 "deltakit"]
    else:
        chips = ["Klipper: FLSun stock", "stock"]
    facts = [tuple(chips)]
    if not mcu:
        facts.append(("Mainboard: not known yet", "unknown"))
    elif is_stock_mcu(mcu):
        facts.append(("Mainboard: FLSun stock %s" % short_version(mcu),
                      "stock"))
    else:
        facts.append(("Mainboard: DeltaKit %s" % short_version(mcu),
                      "deltakit"))
    return facts


# --- Drawing ----------------------------------------------------------------

def wrap(text, width):
    out = []
    for para in str(text).split("\n"):
        line = ""
        for word in para.split(" "):
            while len(word) > width:
                if line:
                    out.append(line)
                    line = ""
                out.append(word[:width])
                word = word[width:]
            if not line:
                line = word
            elif len(line) + 1 + len(word) <= width:
                line += " " + word
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


# Per character, color pair and scale: its pixel rows.
_TABLES = {}


class Canvas:
    """A frame for a screen_log.Framebuffer: rectangles and text in the
    6x12 font, at 1x or 2x."""

    def __init__(self, fb):
        self.fb = fb
        self.width, self.height = fb.width, fb.height
        self.bpp, self.stride = fb.bytes_pp, fb.stride
        self.buf = bytearray(self.stride * self.height)
        self.rect(0, 0, self.width, self.height, BACKGROUND)

    def rect(self, x, y, w, h, rgb):
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.width, x + w), min(self.height, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        row = self.fb.pixel(rgb) * (x1 - x0)
        for yy in range(y0, y1):
            o = yy * self.stride + x0 * self.bpp
            self.buf[o:o + len(row)] = row

    def _glyph(self, i, fg, bg, scale):
        """Character i's pixel rows in these colors, made the first time."""
        key = (i, fg, bg, scale, self.bpp, self.fb.fields)
        rows = _TABLES.get(key)
        if rows is None:
            on, off = self.fb.pixel(fg), self.fb.pixel(bg)
            h = screen_log.CHAR_H
            rows = []
            for b in screen_log.GLYPHS[i * h:(i + 1) * h]:
                row = b"".join((on if b & (0x80 >> x) else off) * scale
                               for x in range(screen_log.CHAR_W))
                rows.extend([row] * scale)
            _TABLES[key] = rows
        return rows

    def text(self, x, y, text, fg, bg, scale=1):
        """Draws text from (x, y), cut at the right edge. Returns its width."""
        cw = screen_log.CHAR_W * scale
        text = str(text)[:max(0, (self.width - x) // cw)]
        if not text:
            return 0
        first = screen_log.FIRST_CHAR
        glyphs = [self._glyph((ord(c) if first <= ord(c) < 0x7f
                               else ord("?")) - first, fg, bg, scale)
                  for c in text]
        for r in range(screen_log.CHAR_H * scale):
            yy = y + r
            if yy >= self.height:
                break
            row = b"".join(g[r] for g in glyphs)
            o = yy * self.stride + x * self.bpp
            self.buf[o:o + len(row)] = row
        return len(text) * cw

    def frame(self):
        return bytes(self.buf)


def render(canvas, page, facts, tapped_ok):
    """Draws the page. tapped_ok: a tap would give the screen back now."""
    W, H = canvas.width, canvas.height
    cw, ch = screen_log.CHAR_W, screen_log.CHAR_H
    tone = page.get("tone") if page.get("tone") in TONES else "busy"
    bar, word = TONES[tone]
    # The top bar: what is upgraded, and how it stands.
    canvas.rect(0, 0, W, 28, bar)
    room = (W - 18 - len(word) * cw) // (cw * 2)
    title = str(page.get("title") or "DeltaKit")[:room]
    canvas.text(6, 2, title, WHITE, bar, 2)
    canvas.text(W - 6 - len(word) * cw, 9, word, WHITE, bar)
    y = 32
    # What the printer has right now.
    # Too long for one row: the longest is shortened until they all fit.
    labels = [label for label, _ in facts]
    room = W - 12 - 6 * (len(labels) - 1)
    while sum(len(l) * cw + 10 for l in labels) > room and any(labels):
        i = max(range(len(labels)), key=lambda j: len(labels[j]))
        labels[i] = labels[i][:-1]
    x = 6
    for label, (_, kind) in zip(labels, facts):
        color = CHIP_COLORS.get(kind, CHIP_COLORS["unknown"])
        w = len(label) * cw + 10
        canvas.rect(x, y, w, 16, color)
        canvas.text(x + 5, y + 2, label, WHITE, color)
        x += w + 6
    y += 22
    hold = page.get("hold", True)
    footer = page.get("footer")
    if footer is None:
        footer = TAP_ANYWHERE if not hold else (
            DONT_SWITCH_OFF if tone == "busy" else "")
    if not hold and not tapped_ok:
        footer = ""
    bottom = H - (20 if footer else 0)
    cols2 = (W - 12) // (cw * 2)
    cols1 = (W - 12) // cw

    def line2(text, color):
        nonlocal y
        for part in wrap(text, cols2):
            if y + 2 * ch > bottom:
                return
            canvas.text(6, y, part, color, BACKGROUND, 2)
            y += 2 * ch + 2

    def line1(text, color):
        nonlocal y
        for part in wrap(text, cols1):
            if y + ch > bottom:
                return
            canvas.text(6, y, part, color, BACKGROUND)
            y += ch + 1

    line2(page.get("heading") or "", HEADING)
    y += 4
    progress = page.get("progress")
    if isinstance(progress, (int, float)) and y + 16 <= bottom:
        p = min(1.0, max(0.0, float(progress)))
        label = "%3d %%" % round(p * 100)
        bw = W - 12 - (len(label) + 1) * cw
        canvas.rect(6, y + 1, bw, 12, PROGRESS_BACK)
        canvas.rect(6, y + 1, int(bw * p), 12, PROGRESS_FILL)
        canvas.text(W - 6 - len(label) * cw, y + 1, label, TEXT, BACKGROUND)
        y += 18
    for text in page.get("big") or ():
        line2(text, BIG)
    for text in page.get("lines") or ():
        line1(text, TEXT)
    # The newest output lines, in the room that is left.
    logs = []
    for text in page.get("log") or ():
        for part in wrap(text, cols1):
            logs.append((part, ERROR_TEXT if screen_log._is_error(text)
                         else DIM))
    if logs:
        y += 3
        rows = max(0, (bottom - y) // (ch + 1))
        for text, color in logs[len(logs) - rows:] if rows else []:
            canvas.text(6, y, text, color, BACKGROUND)
            y += ch + 1
    if footer:
        canvas.rect(0, H - 20, W, 20, FOOTER)
        canvas.text(max(6, (W - len(footer) * cw) // 2), H - 16, footer,
                    WHITE, FOOTER)


# --- Touch ------------------------------------------------------------------

EV_KEY, EV_ABS = 1, 3
BTN_LEFT, BTN_TOUCH = 0x110, 0x14a
ABS_MT_TRACKING_ID = 0x39
EVENT = struct.Struct("llHHi")


def _eviocgbit(ev, length):
    return (2 << 30) | (length << 16) | (ord("E") << 8) | (0x20 + ev)


class Taps:
    """Counts finger lifts on the touch panels (and mouse clicks), without
    grabbing them: the screen app reads them again once it is back."""

    def __init__(self):
        self.fds = []
        for path in sorted(glob.glob("/dev/input/event*")):
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            try:
                bits = fcntl.ioctl(fd, _eviocgbit(0, 4), bytes(4))
                if struct.unpack("<I", bits)[0] & (1 << EV_ABS):
                    self.fds.append(fd)
                    continue
            except OSError:
                pass
            os.close(fd)

    def read(self):
        """Taps since the last call."""
        taps = 0
        if not self.fds:
            return 0
        ready, _, _ = select.select(self.fds, [], [], 0)
        for fd in ready:
            try:
                data = os.read(fd, EVENT.size * 64)
            except OSError:
                continue
            for i in range(0, len(data) - EVENT.size + 1, EVENT.size):
                _, _, type_, code, value = EVENT.unpack_from(data, i)
                if ((type_ == EV_KEY and code in (BTN_TOUCH, BTN_LEFT)
                     and value == 0)
                        or (type_ == EV_ABS and code == ABS_MT_TRACKING_ID
                            and value == -1)):
                    taps += 1
        return taps

    def close(self):
        for fd in self.fds:
            os.close(fd)
        self.fds = []


# --- The service ------------------------------------------------------------

class ScreenApp:
    """Stops and starts the screen app (FLSun's or HelixScreen) through the
    HelixScreen hook, as the install log does."""

    def __init__(self):
        import deltakit_updater as du
        self.du = du
        hook, self.helix_dir = du._screen_hook(du.load_registry())
        if hook is None:
            raise RuntimeError("the HelixScreen hook is missing")
        self.hook = hook

    def running(self):
        return bool(self.hook._screen_pids(self.helix_dir))

    def stop(self):
        self.hook._stop_screen(self.helix_dir)

    def start(self):
        self.hook._start_screen(_log)


def screen_allowed():
    try:
        import deltakit_updater as du
        if du.printer_model() != "t1":
            return False
    except Exception as e:
        _log("Status page not shown: %s" % e)
        return False
    if not os.path.exists(screen_log.FB):
        return False
    return subprocess.call(["systemctl", "is-active", "--quiet",
                            "monitor.service"]) != 0


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def install_log_active():
    """The install log (screen_log.py) is on the screen."""
    try:
        with open(screen_log.MARKER) as f:
            return _pid_alive(int(f.read().strip()))
    except (OSError, ValueError):
        return False


def _dismissed_id():
    try:
        with open(DISMISSED_FILE) as f:
            return f.read().strip()
    except OSError:
        return None


def _showable(page):
    if page is None:
        return False
    if page.get("expires") and time.time() > page["expires"]:
        return False
    return page.get("hold", True) or page.get("id") != _dismissed_id()


def _stopped_page(page):
    """The page of a program that ended without taking it down."""
    page = dict(page)
    page.update(
        tone="error", hold=False, pid=None, progress=None, footer=None,
        id=page.get("id", "") + ".stopped",
        heading="Stopped before it finished",
        big=[],
        lines=[page.get("heading") or "",
               "The program doing this ended. Nothing more is happening; "
               "see its output (or run it again) to carry on."])
    return page


class Facts(threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self, daemon=True)
        self.value = [("Klipper: ...", "unknown"),
                      ("Mainboard: ...", "unknown")]
        self.changed = threading.Event()

    def run(self):
        while True:
            try:
                value = system_facts()
            except Exception:
                value = self.value
            if value != self.value:
                self.value = value
                self.changed.set()
            time.sleep(FACTS_INTERVAL)


def serve():
    page = read_status()
    if not _showable(page):
        mark_drawn(page)
        return 0
    if not screen_allowed():
        _log("Status page not shown on this printer")
        mark_drawn(page)
        return 0
    if install_log_active():
        _log("Status page not shown: the install log is on the screen")
        mark_drawn(page)
        return 0
    try:
        fb = screen_log.Framebuffer()
    except OSError as e:
        _log("Status page not shown: %s" % e)
        mark_drawn(page)
        return 0
    # The page goes up at once, with what the files say; the screen app is
    # stopped and Moonraker asked meanwhile.
    facts = Facts()
    facts.value = system_facts(ask=False)
    canvas = Canvas(fb)
    render(canvas, page, facts.value, False)
    fb.write(canvas.frame())
    mark_drawn(page)
    _log("Status page drawn %.1f s after this started" % (time.time() - STARTED))
    try:
        app = ScreenApp()
    except Exception as e:
        fb.close()
        _log("Status page not shown: %s" % e)
        return 0
    stopping = threading.Thread(target=app.stop, daemon=True)
    stopping.start()
    facts.start()
    taps = Taps()
    try:
        while True:
            _log("Status page up: %s" % (page or {}).get("heading"))
            stopping = _show(fb, app, facts, taps, stopping)
            # A page that came while this one went: show it straight away
            # (a start request now would find the service still running).
            time.sleep(0.3)
            page = read_status()
            if not _showable(page) or install_log_active():
                mark_drawn(page)
                break
    finally:
        taps.close()
        stopping.join(10)
        if not install_log_active():
            # The screen app takes a while to draw: meanwhile the screen says
            # what's coming, rather than keep a page that has gone.
            canvas = Canvas(fb)
            text = "Starting the printer screen..."
            canvas.text((fb.width - len(text) * 12) // 2, fb.height // 2 - 12,
                        text, TEXT, BACKGROUND, 2)
            try:
                fb.write(canvas.frame())
            except OSError:
                pass
        fb.close()
        if install_log_active():
            # The install log starts the screen when it ends.
            _log("Status page down; the install log has the screen")
        else:
            _log("Status page down; starting the screen")
            try:
                app.start()
            except Exception as e:
                _log("Could not start the screen again: %s" % e)
    return 0


def _show(fb, app, facts, taps, stopping):
    """Shows the page until it goes. Returns the screen app's stop thread."""
    page = None
    page_id = None
    shown_at = time.time()
    last_key = None
    mtime = -1
    last_check = time.time()
    was_stopping = stopping.is_alive()
    taps.read()
    while True:
        try:
            m = os.stat(STATUS_FILE).st_mtime_ns
        except OSError:
            m = None
        if m != mtime:
            mtime = m
            page = read_status()
            if page is not None and page.get("id") != page_id:
                page_id = page.get("id")
                shown_at = time.time()
        if not _showable(page) or install_log_active():
            mark_drawn(page)
            return stopping
        if page.get("pid") and not _pid_alive(page["pid"]):
            # Its program ended without taking the page down.
            write_status(_stopped_page(page))
            continue
        tapped_ok = (not page.get("hold", True)
                     and time.time() - shown_at >= TAP_GRACE)
        if taps.read() and tapped_ok:
            with open(DISMISSED_FILE, "w") as f:
                f.write(page.get("id", ""))
            _log("Status page tapped away")
            return stopping
        if was_stopping and not stopping.is_alive():
            # The screen app may have drawn over the page before it went.
            last_key = None
        was_stopping = stopping.is_alive()
        key = (json.dumps(page, sort_keys=True), tuple(facts.value),
               tapped_ok)
        if key != last_key:
            last_key = key
            canvas = Canvas(fb)
            render(canvas, page, facts.value, tapped_ok)
            fb.write(canvas.frame())
            mark_drawn(page)
        now = time.time()
        if now - last_check >= SCREEN_CHECK_INTERVAL and not was_stopping:
            last_check = now
            if app.running():
                # Started again (FLSun's boot script, the install log).
                stopping = threading.Thread(target=app.stop, daemon=True)
                stopping.start()
                was_stopping = True
        time.sleep(REDRAW_INTERVAL)


def boot():
    """Runs the boot hooks of unfinished upgrades, one after the other."""
    for path in sorted(glob.glob(os.path.join(HOOK_DIR, "*.json"))):
        try:
            with open(path) as f:
                argv = json.load(f)["run"]
            if not argv or not all(isinstance(a, str) for a in argv):
                raise ValueError("no command")
        except (OSError, ValueError, KeyError, TypeError) as e:
            _log("%s: %s" % (path, e))
            continue
        _log("Boot hook %s: %s" % (os.path.basename(path), " ".join(argv)))
        try:
            subprocess.run(argv, timeout=HOOK_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as e:
            _log("%s: %s" % (path, e))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="The DeltaKit status page on the touchscreen")
    sub = parser.add_subparsers(dest="cmd")
    s = sub.add_parser("show")
    s.add_argument("--title", required=True)
    s.add_argument("--heading", required=True)
    s.add_argument("--big", action="append", default=[])
    s.add_argument("--line", action="append", default=[])
    s.add_argument("--tone", choices=sorted(TONES), default="busy")
    s.add_argument("--no-hold", action="store_true")
    s.add_argument("--pid", type=int)
    s.add_argument("--expires", type=float)
    s.add_argument("--wait", type=float, default=0,
                   help="seconds to wait for the page to be up")
    c = sub.add_parser("clear")
    c.add_argument("--title")
    h = sub.add_parser("hook-add")
    h.add_argument("name")
    h.add_argument("command", nargs=argparse.REMAINDER)
    r = sub.add_parser("hook-remove")
    r.add_argument("name")
    sub.add_parser("serve")
    sub.add_parser("boot")
    args = parser.parse_args(argv)
    if args.cmd == "serve":
        return serve()
    if args.cmd == "boot":
        return boot()
    if args.cmd == "show":
        page = {
            "id": new_id(args.pid),
            "title": args.title, "heading": args.heading, "big": args.big,
            "lines": args.line, "progress": None, "tone": args.tone,
            "hold": not args.no_hold, "footer": None, "pid": args.pid,
            "expires": time.time() + args.expires if args.expires else None,
            "log": [], "time": time.time()}
        write_status(page)
        _start_service()
        if args.wait:
            wait_drawn(page["id"], args.wait)
        return 0
    if args.cmd == "clear":
        page = read_status()
        if page is not None and (not args.title
                                 or page.get("title") == args.title):
            _remove(STATUS_FILE)
        return 0
    if args.cmd == "hook-add":
        command = args.command[1:] if args.command[:1] == ["--"] \
            else args.command
        return 0 if command and add_boot_hook(args.name, command) else 1
    if args.cmd == "hook-remove":
        remove_boot_hook(args.name)
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
