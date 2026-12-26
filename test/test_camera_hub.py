#!/usr/bin/env python3
"""FLSun's camera rules, extended to cameras behind a USB hub.

    python3 test/test_camera_hub.py
"""

import fnmatch
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_rename import fu  # noqa: E402

# /etc/udev/rules.d/10-video.rules of a T1
FLSUN = """\
SUBSYSTEM=="video4linux", ATTR{index}=="0", KERNELS=="3-1.3:1.0",MODE="0777", SYMLINK+="video9"
SUBSYSTEM=="video4linux", ATTR{index}=="0", KERNELS=="3-1.2:1.0",MODE="0777", SYMLINK+="video9"
SUBSYSTEM=="video4linux", ATTR{index}=="0", KERNELS=="1-1.1:1.0",MODE="0777", SYMLINK+="video_1"
SUBSYSTEM=="video4linux", ATTR{index}=="0", KERNELS=="1-1.3:1.0",MODE="0777", SYMLINK+="video_2"

"""


class CameraHub(unittest.TestCase):
    def test_ports(self):
        patterns = re.findall(r'KERNELS=="([^"]+)"', fu.camera_hub_rules(FLSUN))
        self.assertEqual(patterns, ["3-1.3.*:1.0", "3-1.2.*:1.0"])

        def hit(port):
            return any(fnmatch.fnmatchcase(port, p) for p in patterns)
        self.assertTrue(hit("3-1.3.2:1.0"))         # a hub
        self.assertTrue(hit("3-1.2.4.1:1.0"))       # a hub on a hub
        self.assertFalse(hit("3-1.3:1.0"))          # FLSun's own rule has it
        self.assertFalse(hit("3-1.4.2:1.0"))
        self.assertFalse(hit("1-1.3.2:1.0"))

    def test_nothing_to_extend(self):
        self.assertEqual(fu.camera_hub_rules(""), "")
        self.assertEqual(fu.camera_hub_rules("# " + FLSUN.splitlines()[0]), "")

    def test_written_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            stock, ours = os.path.join(tmp, "10"), os.path.join(tmp, "11")
            with mock.patch.object(fu, "CAMERA_RULES", stock), \
                    mock.patch.object(fu, "CAMERA_HUB_RULES", ours), \
                    mock.patch.object(fu, "log"), \
                    mock.patch.object(fu, "run") as run:
                fu.fix_camera_hub()                 # no FLSun rules: the V400
                self.assertFalse(os.path.exists(ours))
                with open(stock, "w") as f:
                    f.write(FLSUN)
                fu.fix_camera_hub()
                self.assertEqual(run.call_count, 2)
                fu.fix_camera_hub()
                self.assertEqual(run.call_count, 2)
                with open(ours) as f:
                    self.assertEqual(f.read(), fu.camera_hub_rules(FLSUN))


if __name__ == "__main__":
    unittest.main()
