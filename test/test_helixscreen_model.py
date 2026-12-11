#!/usr/bin/env python3
"""The HelixScreen hook on a T1 and on an S1: model detection, the release a
new install starts from, its settings, and FLSun's own start script.

    python3 test/test_helixscreen_model.py
"""

import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HelixModel(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.h = load("helix_hook", "hooks/helixscreen.py")
        self.h.QT_DIR = self.dir
        self.h.PRODUCT_INI = os.path.join(self.dir, "product.ini")
        self.h.STARTBOOT = os.path.join(self.dir, "startboot.sh")
        self.h.STARTBOOT_FLSUN = self.h.STARTBOOT + ".flsun"
        self.logs = []

    def log(self, msg):
        self.logs.append(msg)

    def product(self, value):
        with open(self.h.PRODUCT_INI, "w") as f:
            f.write("[Product]\nProductType=%s\n" % value)

    def test_model(self):
        self.assertEqual(self.h._model(), "t1")
        open(os.path.join(self.dir, "3d_print_gui"), "w").close()
        self.assertEqual(self.h._model(), "s1")
        open(os.path.join(self.dir, "TUI"), "w").close()
        self.assertEqual(self.h._model(), "t1")
        for value in ("S1", "S1Pro"):
            self.product(value)
            self.assertEqual(self.h._model(), "s1")
        self.product("T1Pro")
        self.assertEqual(self.h._model(), "t1")

    def test_accepts_release(self):
        ok = lambda tag: self.h.accepts_release({}, tag, self.log)
        self.assertTrue(ok("v1.1.3"))
        self.product("S1")
        for tag in ("v1.1.3", "v1.2.0-alpha.5", "v1.1.0-beta.10", "nightly"):
            self.assertFalse(ok(tag), tag)
        for tag in ("v1.2.0-alpha.6", "v1.2.0-alpha.10", "v1.2.0-beta.1",
                    "v1.2.0", "v1.3.0-alpha.1"):
            self.assertTrue(ok(tag), tag)

    def settings(self, start):
        root = os.path.join(self.dir, "new")
        shutil.rmtree(root, ignore_errors=True)
        presets = os.path.join(root, "assets", "config", "presets")
        os.makedirs(presets)
        os.makedirs(os.path.join(root, "config"))
        with open(os.path.join(presets, "flsun_t1.json"), "w") as f:
            json.dump({"preset": "flsun_t1"}, f)
        path = os.path.join(root, "config", "settings.json")
        with open(path, "w") as f:
            json.dump(start, f)
        self.h._screen_settings(root, self.log)
        with open(path) as f:
            return json.load(f)

    def test_settings(self):
        t1 = self.settings({"preset": "cc1"})
        self.assertEqual(t1["preset"], "flsun_t1")
        self.assertTrue(t1["input"]["touch_range"]["swap_axes"])
        self.product("S1Pro")
        s1 = self.settings({"preset": "cc1"})
        self.assertNotIn("preset", s1)
        self.assertNotIn("input", s1)
        self.assertFalse(s1["wizard_completed"])
        mine = {"wizard_completed": True, "theme": "x"}
        self.assertEqual(self.settings(mine), mine)

    def test_stock_script(self):
        t1, s1 = self.h.STOCK_SCRIPTS["t1"], self.h.STOCK_SCRIPTS["s1"]
        self.assertTrue(self.h._is_stock_script(t1))
        self.assertFalse(self.h._is_stock_script(s1))
        self.product("S1")
        self.assertTrue(self.h._is_stock_script(s1))
        self.assertFalse(self.h._is_stock_script(t1))
        self.h._repair_stock_script(self.log)
        with open(self.h.STARTBOOT_FLSUN, "rb") as f, open(s1, "rb") as g:
            self.assertEqual(f.read(), g.read())

    def test_s1_script_is_kept(self):
        self.product("S1")
        shutil.copy(self.h.STOCK_SCRIPTS["s1"], self.h.STARTBOOT)
        with open(self.h.STARTBOOT, "a") as f:
            f.write("# this printer's own\n")
        self.h.WIFI_SCRIPT = os.path.join(self.dir, "wifi.sh")
        self.h._install_boot_script(self.log)
        with open(self.h.STARTBOOT_FLSUN, "rb") as f:
            self.assertIn(b"this printer's own", f.read())
        self.assertTrue(self.h._is_helix_script(self.h.STARTBOOT))

    def test_find_release(self):
        class Pi:
            pw_uid = pw_gid = 0
            pw_dir = "/home/pi"
        with mock.patch("pwd.getpwnam", return_value=Pi()):
            fu = load("flsun_updater", "flsun_updater.py")
        releases = [{"tag_name": t, "prerelease": "-" in t, "assets": [
            {"name": "helixscreen-cc1.zip", "browser_download_url": t}]}
            for t in ("v1.1.4", "v1.2.0-alpha.8", "v1.2.0-alpha.5")]
        p = {"repo": "a/b", "asset_name": "helixscreen-cc1.zip"}
        for model, want in (("t1", "v1.1.4"), ("s1", "v1.2.0-alpha.8")):
            self.h._model = lambda m=model: m
            body = io.BytesIO(json.dumps(releases).encode())
            with mock.patch.object(fu.urllib.request, "urlopen", return_value=body), \
                    mock.patch.object(fu, "load_hook", return_value=self.h), \
                    mock.patch.object(fu, "log"):
                self.assertEqual(fu.find_release(p, "beta")[0], want)


if __name__ == "__main__":
    unittest.main()
