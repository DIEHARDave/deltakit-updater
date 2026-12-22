#!/usr/bin/env python3
"""The install log on the screen: which lines are shown in red. A failure
is; a line that only mentions one (a fix, a check run again) isn't.

    python3 test/test_screen_log.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import screen_log  # noqa: E402

RED = [
    "  could not download https://example.com/x.tar",
    "Couldn't update the USB stick sda1: busy; remove the stick, or ...",
    "  Unpacking failed; the moved files are still beside it",
    "  refresh failed: HTTP 500",
    "install.sh failed:",
    "Update failed: no space left",
    "  flsun_klipper was not installed; it will be tried again at the next run",
    "nginx rejected the error_log fix, so it was undone:",
    "WARNING: couldn't add DeltaKit Theme",
    "E: Unable to locate package foo",
    "fatal: unable to access 'https://github.com/x.git/'",
    "error: externally-managed-environment",
    "Traceback (most recent call last):",
    "ERROR: could not set the clock",
]
PLAIN = [
    "Disabling monitor.service: FLSun's /etc/monitor has a syntax error",
    'Stopped nginx logging webcam errors to /usr/share/nginx/off ("error_log off;" in mainsail)',
    "Removed /usr/share/nginx/off (0 MB of webcam errors)",
    "Checking mainsail for updates again (last check failed or had the wrong time)",
    "Installed /etc/systemd/system/deltakit-updater-usb.service",
    "Restarting klipper",
]


class IsError(unittest.TestCase):
    def test_failures_are_red(self):
        for line in RED:
            with self.subTest(line=line):
                self.assertTrue(screen_log._is_error(line))

    def test_mentions_are_not(self):
        for line in PLAIN:
            with self.subTest(line=line):
                self.assertFalse(screen_log._is_error(line))


if __name__ == "__main__":
    unittest.main()
