#!/usr/bin/env python3
"""The status page of an upgrade on the touchscreen (screen_status.py):
drawing every kind of page, the writer, and when a page is up.

    python3 test/test_screen_status.py
"""

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import screen_log  # noqa: E402
import screen_status as ss  # noqa: E402


class FakeFB(screen_log.Framebuffer):
    """The T1's framebuffer, without the device: 480x272, 32 bpp."""

    def __init__(self, bpp=32):
        self.width, self.height = 480, 272
        self.yoffset = 0
        self.bpp = bpp
        if bpp == 32:
            self.fields = ((16, 8), (8, 8), (0, 8))
        else:
            self.fields = ((11, 5), (5, 6), (0, 5))
        self.bytes_pp = bpp // 8
        self.stride = self.width * self.bytes_pp


FACTS = [("Klipper: DeltaKit v0.14.0", "deltakit"),
         ("Mainboard: FLSun stock v0.10.0-439-gdfa5afdf", "stock")]


def page(**kw):
    p = {"id": "1.1", "title": "Mainboard firmware update",
         "heading": "Step 2 of 8: Back up the mainboard", "big": [],
         "lines": [], "progress": None, "tone": "busy", "hold": True,
         "footer": None, "pid": None, "expires": None, "log": []}
    p.update(kw)
    return p


class DrawTests(unittest.TestCase):
    def draw(self, p, bpp=32, tapped_ok=True):
        fb = FakeFB(bpp)
        canvas = ss.Canvas(fb)
        ss.render(canvas, p, FACTS, tapped_ok)
        frame = canvas.frame()
        self.assertEqual(len(frame), fb.stride * fb.height)
        return fb, frame

    def pixel(self, fb, frame, x, y):
        o = y * fb.stride + x * fb.bytes_pp
        return frame[o:o + fb.bytes_pp]

    def test_every_tone_and_both_depths(self):
        for tone in ss.TONES:
            for bpp in (32, 16):
                fb, frame = self.draw(page(tone=tone, progress=0.5), bpp)
                # The top bar has the tone's color.
                self.assertEqual(self.pixel(fb, frame, 1, 1),
                                 fb.pixel(ss.TONES[tone][0]))

    def test_long_text_is_wrapped_and_cut_not_drawn_past_the_screen(self):
        long = "word " * 200
        self.draw(page(heading=long, big=[long] * 5, lines=[long] * 20,
                       log=[long] * 50, progress=1.5))

    def test_footer_says_how_to_go_back_only_when_allowed(self):
        fb, held = self.draw(page(hold=True))
        _, free = self.draw(page(hold=False))
        _, early = self.draw(page(hold=False), tapped_ok=False)
        bottom = (5, fb.height - 5)
        self.assertEqual(self.pixel(fb, free, *bottom),
                         fb.pixel(ss.FOOTER))
        self.assertEqual(self.pixel(fb, held, *bottom),
                         fb.pixel(ss.FOOTER))   # "don't switch off"
        self.assertEqual(self.pixel(fb, early, *bottom),
                         fb.pixel(ss.BACKGROUND))

    def test_both_chips_always_show(self):
        fb = FakeFB()
        canvas = ss.Canvas(fb)
        long = [("Klipper: DeltaKit " + "x" * 60, "deltakit"),
                ("Mainboard: FLSun stock " + "y" * 60, "stock")]
        ss.render(canvas, page(), long, True)
        frame = canvas.frame()
        # The second chip ends the row: its top edge near the right end.
        o = 32 * fb.stride + (fb.width - 30) * fb.bytes_pp
        self.assertEqual(frame[o:o + 4], fb.pixel(ss.CHIP_COLORS["stock"]))

    def test_wrap(self):
        self.assertEqual(ss.wrap("aa bb cc", 5), ["aa bb", "cc"])
        self.assertEqual(ss.wrap("abcdefgh", 3), ["abc", "def", "gh"])
        self.assertEqual(ss.wrap("a\nb", 10), ["a", "b"])


class FactTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(ss.short_version("v0.14.0-0-gc9559fa04"), "v0.14.0")
        self.assertEqual(ss.short_version("v0.13.0-816-gee2c6fb6b"),
                         "v0.13.0-816")
        self.assertEqual(ss.short_version("v0.14.0-dirty"), "v0.14.0")
        self.assertEqual(ss.short_version("v0.14.0-17-g9ef7a5b01-kiln"),
                         "v0.14.0-17-kiln")
        self.assertEqual(ss.short_version("v1.0.6.3-18-g9d78b20"),
                         "v1.0.6.3-18")
        self.assertTrue(ss.is_stock_mcu("v0.10.0-439-gdfa5afdf"))
        self.assertTrue(ss.is_stock_mcu("v1.0.6.3-18-g9d78b20"))
        self.assertFalse(ss.is_stock_mcu("v0.14.0-0-gc9559fa04"))

    def facts(self, deltakit, klipper, mcu, recorded=None):
        def moonraker(path, timeout=2):
            if path == "/printer/info":
                if klipper is None:
                    raise OSError("down")
                return {"software_version": klipper}
            if mcu is None:
                raise OSError("down")
            return {"status": {"mcu": {"mcu_version": mcu}}}
        with tempfile.TemporaryDirectory() as tmp:
            dropin = os.path.join(tmp, "dropin.conf")
            version = os.path.join(tmp, "mcu_version")
            if deltakit:
                open(dropin, "w").close()
            if recorded:
                with open(version, "w") as f:
                    f.write(recorded + "\n")
            with mock.patch.object(ss, "DELTAKIT_DROPIN", dropin), \
                    mock.patch.object(ss, "MCU_VERSION_FILE", version), \
                    mock.patch.object(ss, "_moonraker", moonraker):
                return ss.system_facts()

    def test_deltakit_on_stock_mainboard(self):
        self.assertEqual(
            self.facts(True, "v0.14.0-0-gc9559fa04", "v0.10.0-439-gdfa5afdf"),
            [("Klipper: DeltaKit v0.14.0", "deltakit"),
             ("Mainboard: FLSun stock v0.10.0-439", "stock")])

    def test_stock_klipper(self):
        self.assertEqual(
            self.facts(False, "v0.10.0-451", "v0.10.0-439-gdfa5afdf")[0],
            ("Klipper: FLSun stock", "stock"))

    def test_running_klipper_counts_over_the_drop_in(self):
        # Mid-switch: the drop-in is gone but upstream Klipper still runs.
        self.assertEqual(
            self.facts(False, "v0.14.0-0-gc9559fa04", None)[0],
            ("Klipper: DeltaKit v0.14.0", "deltakit"))
        self.assertEqual(self.facts(True, "v0.10.0-451-gada571ec", None)[0],
                         ("Klipper: FLSun stock", "stock"))

    def test_klipper_stopped_uses_the_recorded_mainboard_version(self):
        self.assertEqual(
            self.facts(True, None, None, "v0.14.0-0-gc9559fa04")[1],
            ("Mainboard: DeltaKit v0.14.0", "deltakit"))
        self.assertEqual(self.facts(False, None, None)[1][1], "unknown")


class WriterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        run = self.tmp.name
        self.patches = [
            mock.patch.object(ss, "RUN_DIR", run),
            mock.patch.object(ss, "STATUS_FILE", run + "/status.json"),
            mock.patch.object(ss, "DISMISSED_FILE", run + "/dismissed"),
            mock.patch.object(ss, "DRAWN_FILE", run + "/drawn"),
            mock.patch.object(ss, "HOOK_DIR", run + "/hooks"),
            mock.patch.object(ss, "_start_service"),
            mock.patch.object(screen_log, "MARKER", run + "/install-log"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_show_log_progress_clear(self):
        st = ss.Status("Mainboard firmware update")
        st.show("Step 2 of 8: Back up", lines=["About 12 minutes"])
        p = ss.read_status()
        self.assertEqual(p["pid"], os.getpid())
        self.assertTrue(p["hold"])
        st.log("\x1b[32mOK\x1b[0m   read\tit")
        st.progress(0.25)
        st.flush()
        p = ss.read_status()
        self.assertEqual(p["log"], ["OK   read    it"])
        self.assertEqual(p["progress"], 0.25)
        # A new page starts a new log unless asked to keep it.
        st.show("Waiting", hold=False, log=True)
        self.assertEqual(ss.read_status()["log"], ["OK   read    it"])
        st.show("Step 3")
        self.assertEqual(ss.read_status()["log"], [])
        st.clear()
        self.assertIsNone(ss.read_status())

    def test_clear_leaves_another_programs_page(self):
        a, b = ss.Status("a"), ss.Status("b")
        a.show("from a")
        b.show("from b")
        a.clear()
        self.assertEqual(ss.read_status()["heading"], "from b")

    def test_kept_page_outlives_its_program(self):
        st = ss.Status("x")
        st.show("Switch it off and on", tone="action", keep=True)
        self.assertIsNone(ss.read_status()["pid"])

    def test_showable(self):
        self.assertFalse(ss._showable(None))
        self.assertTrue(ss._showable(page()))
        self.assertFalse(ss._showable(page(expires=time.time() - 1)))
        with open(ss.DISMISSED_FILE, "w") as f:
            f.write("1.1")
        self.assertFalse(ss._showable(page(hold=False)))
        self.assertTrue(ss._showable(page(hold=True)))   # can't be tapped away
        self.assertTrue(ss._showable(page(hold=False, id="1.2")))

    def test_holding_page_waits_until_drawn(self):
        with mock.patch.object(ss.os, "geteuid", return_value=0):
            ss.mark_drawn({"id": "a"})
            t0 = time.time()
            ss.wait_drawn("a", 5)
            self.assertLess(time.time() - t0, 1)
            t0 = time.time()
            ss.wait_drawn("b", 0.5)
            self.assertGreaterEqual(time.time() - t0, 0.5)

    def test_stopped_page(self):
        p = ss._stopped_page(page(pid=123))
        self.assertEqual(p["tone"], "error")
        self.assertFalse(p["hold"])
        self.assertIsNone(p["pid"])
        self.assertIn("Back up the mainboard", p["lines"][0])

    def test_install_log_marker(self):
        self.assertFalse(ss.install_log_active())
        with open(screen_log.MARKER, "w") as f:
            f.write(str(os.getpid()))
        self.assertTrue(ss.install_log_active())
        with open(screen_log.MARKER, "w") as f:
            f.write("999999")   # gone
        self.assertFalse(ss.install_log_active())

    def test_boot_hooks(self):
        ran = []
        self.assertTrue(ss.add_boot_hook("mainboard-update",
                                         ["/usr/bin/true", "screen"]))
        with open(os.path.join(ss.HOOK_DIR, "broken.json"), "w") as f:
            f.write("{")
        with mock.patch.object(ss.subprocess, "run",
                               lambda argv, timeout: ran.append(argv)):
            ss.boot()
        self.assertEqual(ran, [["/usr/bin/true", "screen"]])
        ss.remove_boot_hook("mainboard-update")
        self.assertFalse(os.path.exists(
            os.path.join(ss.HOOK_DIR, "mainboard-update.json")))

    def test_boot_hook_on_disk_before_returning(self):
        """The power switch cuts the power right after the page that asks for
        it: the hook's data and its directory entry are synced first (a new
        file not yet flushed came back empty in the simulator)."""
        real_fsync = os.fsync
        with mock.patch.object(ss.os, "fsync", side_effect=real_fsync) as fsync:
            self.assertTrue(ss.add_boot_hook("mainboard-update", ["x"]))
            added = fsync.call_count
            ss.remove_boot_hook("mainboard-update")
        # the file, then the directory; the directory again after removing
        self.assertEqual(added, 2)
        self.assertEqual(fsync.call_count, 3)

    def test_cli_show_and_clear(self):
        ss.main(["show", "--title", "Klipper", "--heading", "Switching",
                 "--line", "a minute", "--pid", "42"])
        p = ss.read_status()
        self.assertEqual((p["title"], p["pid"], p["lines"]),
                         ("Klipper", 42, ["a minute"]))
        ss.main(["clear", "--title", "Other"])
        self.assertIsNotNone(ss.read_status())
        ss.main(["clear", "--title", "Klipper"])
        self.assertIsNone(ss.read_status())


if __name__ == "__main__":
    unittest.main()
