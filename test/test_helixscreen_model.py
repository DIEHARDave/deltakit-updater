#!/usr/bin/env python3
"""The HelixScreen hook on a T1, an S1 and a V400: model detection, the release a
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
        self.printername = os.path.join(self.dir, "printername.cfg")
        self.h.PRINTERNAME_CFGS = [self.printername]
        self.logs = []

    def v400(self):
        with open(self.printername, "w") as f:
            f.write('"Flsun-V400"\n')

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
        self.v400()
        self.assertEqual(self.h._model(), "v400")

    def test_accepts_release(self):
        ok = lambda tag: self.h.accepts_release({}, tag, self.log)
        self.assertTrue(ok("v1.1.3"))
        self.product("S1")
        for tag in ("v1.1.3", "v1.2.0-alpha.5", "v1.1.0-beta.10", "nightly"):
            self.assertFalse(ok(tag), tag)
        for tag in ("v1.2.0-alpha.6", "v1.2.0-alpha.10", "v1.2.0-beta.1",
                    "v1.2.0", "v1.3.0-alpha.1"):
            self.assertTrue(ok(tag), tag)
        self.v400()
        self.assertFalse(ok("v1.1.3"))
        self.assertTrue(ok("v1.2.0-alpha.9"))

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
        self.v400()
        v400 = self.settings({"preset": "cc1"})
        self.assertEqual(v400, {"wizard_completed": False,
                                "display": {"rotate": 0, "rotation_probed": True}})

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
            fu = load("deltakit_updater", "deltakit_updater.py")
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


def elf(path, interp):
    """A minimal 32-bit ARM ELF header with two program headers; the second
    is PT_INTERP (3) for a dynamic binary, PT_LOAD (1) for a static one."""
    import struct
    head = bytearray(52)
    head[:6] = b"\x7fELF\x01\x01"
    struct.pack_into("<H", head, 18, 0x28)
    struct.pack_into("<I", head, 28, 52)
    struct.pack_into("<HH", head, 42, 32, 2)
    ph = struct.pack("<I", 1) + bytes(28) + struct.pack("<I", 3 if interp else 1) + bytes(28)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(bytes(head) + ph)


def point_state_at(h, root):
    h.CC1_ROOT_PARENT = os.path.join(root, "user-resource")
    h.CC1_STATE_ROOT = os.path.join(h.CC1_ROOT_PARENT, "helixscreen-state")
    h.STATE_HOME = os.path.join(root, "var-lib-helixscreen")
    h.CACHE_HOME = os.path.join(root, "var-cache-helixscreen")


class HelixState(unittest.TestCase):
    """HelixScreen's CC1 state root on /user-resource becomes a link to
    /var/lib/helixscreen; removal takes it away again."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.h = load("helix_hook_state", "hooks/helixscreen.py")
        point_state_at(self.h, self.dir)
        self.logs = []

    def test_existing_state_moved_cache_dropped(self):
        h = self.h
        os.makedirs(os.path.join(h.CC1_STATE_ROOT, "cache", "helix_thumbs"))
        with open(os.path.join(h.CC1_STATE_ROOT, "telemetry_device.json"), "w") as f:
            f.write('{"id": "abc"}')
        os.makedirs(h.STATE_HOME)
        with open(os.path.join(h.STATE_HOME, "settings.json.backup"), "w") as f:
            f.write("{}")
        self.assertTrue(h._move_state(self.logs.append))
        self.assertTrue(h._state_moved())
        with open(os.path.join(h.STATE_HOME, "telemetry_device.json")) as f:
            self.assertEqual(f.read(), '{"id": "abc"}')
        self.assertTrue(os.path.exists(os.path.join(h.STATE_HOME, "settings.json.backup")))
        self.assertFalse(os.path.exists(os.path.join(h.STATE_HOME, "cache")))
        self.assertFalse(h._move_state(self.logs.append))

    def test_newer_state_home_wins(self):
        h = self.h
        os.makedirs(h.CC1_STATE_ROOT)
        os.makedirs(h.STATE_HOME)
        for root, text in ((h.CC1_STATE_ROOT, "old"), (h.STATE_HOME, "kept")):
            with open(os.path.join(root, "telemetry_device.json"), "w") as f:
                f.write(text)
        h._move_state(self.logs.append)
        with open(os.path.join(h.STATE_HOME, "telemetry_device.json")) as f:
            self.assertEqual(f.read(), "kept")

    def test_fresh_and_removal(self):
        h = self.h
        h._move_state(self.logs.append)
        self.assertEqual(os.readlink(h.CC1_STATE_ROOT), h.STATE_HOME)
        os.makedirs(os.path.join(h.CACHE_HOME, "plugins"))
        h._unmove_state(self.logs.append)
        self.assertFalse(os.path.lexists(h.CC1_ROOT_PARENT))
        self.assertFalse(os.path.exists(h.CACHE_HOME))
        self.assertTrue(os.path.isdir(h.STATE_HOME))

    def test_removal_keeps_a_real_user_resource(self):
        h = self.h
        h._move_state(self.logs.append)
        os.makedirs(os.path.join(h.CC1_ROOT_PARENT, "something-else"))
        h._unmove_state(self.logs.append)
        self.assertTrue(os.path.isdir(os.path.join(h.CC1_ROOT_PARENT, "something-else")))
        self.assertFalse(os.path.lexists(h.CC1_STATE_ROOT))

    def test_units_set_the_cache(self):
        for unit in ("helixscreen.service", "helixscreen_v400.service"):
            with open(os.path.join(REPO, "hooks", unit)) as f:
                self.assertIn("Environment=HELIX_CACHE_DIR=/var/cache/helixscreen\n",
                              f.read(), unit)


class HelixPackage(unittest.TestCase):
    """_check_package keeps HelixScreen's in-app updates on the cc1 package."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.h = load("helix_hook_pkg", "hooks/helixscreen.py")
        self.info = os.path.join(self.dir, "release_info.json")
        self.bin = os.path.join(self.dir, "bin", "helix-screen")
        self.logs = []

    def write_info(self, info):
        with open(self.info, "w") as f:
            json.dump(info, f)

    def read_info(self):
        with open(self.info) as f:
            return json.load(f)

    def test_cc1_left_alone(self):
        info = {"project_name": "helixscreen", "asset_name": "helixscreen-cc1.zip"}
        self.write_info(info)
        self.h._check_package(self.dir, self.logs.append)
        self.assertEqual(self.read_info(), info)
        self.assertEqual(self.logs, [])

    def test_missing_asset_put_back_for_static_build(self):
        elf(self.bin, interp=False)
        self.write_info({"project_name": "helixscreen", "version": "v1.2.0"})
        self.h._check_package(self.dir, self.logs.append)
        self.assertEqual(self.read_info()["asset_name"], "helixscreen-cc1.zip")
        self.assertEqual(self.read_info()["version"], "v1.2.0")

    def test_missing_file_put_back_for_static_build(self):
        elf(self.bin, interp=False)
        self.h._check_package(self.dir, self.logs.append)
        self.assertEqual(self.read_info()["asset_name"], "helixscreen-cc1.zip")

    def test_dynamic_build_not_labelled_cc1(self):
        elf(self.bin, interp=True)
        self.h._check_package(self.dir, self.logs.append)
        self.assertFalse(os.path.exists(self.info))

    def test_pi32_warns(self):
        elf(self.bin, interp=True)
        self.write_info({"asset_name": "helixscreen-pi32.zip"})
        self.h._check_package(self.dir, self.logs.append)
        self.assertEqual(self.read_info(), {"asset_name": "helixscreen-pi32.zip"})
        self.assertTrue(any("pi32" in l and "WARNING" in l for l in self.logs))


class HelixV400(unittest.TestCase):
    """On the V400, HelixScreen takes KlipperScreen.service's place: no
    FLSun boot script, its own unit, and KlipperScreen back on removal."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.h = load("helix_hook_v400", "hooks/helixscreen.py")
        self.h._model = lambda: "v400"
        self.h.UNIT_FILE = os.path.join(self.dir, "helixscreen.service")
        self.h.ASVC = os.path.join(self.dir, "moonraker.asvc")
        self.h.PD_CONFIG = os.path.join(self.dir, "pd")
        self.h.PD_HELIX = os.path.join(self.h.PD_CONFIG, "helixscreen")
        self.h.CONFIG_BACKUP = os.path.join(self.dir, "backup")
        self.h.STATE_DIR = os.path.join(self.dir, "state")
        self.h.VTCONSOLE_DIR = os.path.join(self.dir, "vtconsole")
        point_state_at(self.h, self.dir)
        for name, bound in (("vtcon0", "1"), ("vtcon1", "0")):
            os.makedirs(os.path.join(self.h.VTCONSOLE_DIR, name))
            with open(os.path.join(self.h.VTCONSOLE_DIR, name, "bind"), "w") as f:
                f.write(bound + "\n")
        self.spec = {"abspath": os.path.join(self.dir, "helixscreen")}
        os.makedirs(os.path.join(self.spec["abspath"], "config"))
        self.ks_enabled = True
        self.calls = []

        def call(cmd, **_kw):
            self.calls.append(cmd)
            if cmd[:3] == ["systemctl", "is-enabled", "--quiet"]:
                if cmd[3] == self.h.KS_UNIT:
                    return 0 if self.ks_enabled else 1
                return 1
            if cmd[0] == "systemctl" and cmd[1] in ("enable", "disable") \
                    and self.h.KS_UNIT in cmd:
                self.ks_enabled = cmd[1] == "enable"
            return 0
        real_exists = os.path.exists
        ks_file = "/etc/systemd/system/" + self.h.KS_UNIT
        for p in (mock.patch.object(self.h.subprocess, "call", side_effect=call),
                  mock.patch.object(self.h.os.path, "exists",
                                    side_effect=lambda x: x == ks_file or real_exists(x)),
                  mock.patch.object(self.h.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def log(self, _msg):
        pass

    def test_install_and_remove(self):
        self.h.after_install(self.spec, self.log)
        self.assertTrue(self.h._state_moved())
        with open(self.h.UNIT_FILE) as f:
            unit = f.read()
        self.assertIn("Conflicts=KlipperScreen.service", unit)
        self.assertIn("/sys/class/vtconsole/vtcon*/bind", unit)
        self.assertIn("ExecStart=/home/pi/helixscreen/bin/helix-launcher.sh", unit)
        self.assertFalse(self.ks_enabled)
        self.assertIn(["systemctl", "start", "helixscreen.service"], self.calls)
        with open(self.h.ASVC) as f:
            self.assertIn("helixscreen", f.read().split())
        self.calls.clear()
        self.h.before_remove(self.spec, self.log)
        self.assertFalse(os.path.exists(self.h.UNIT_FILE))
        self.assertTrue(self.ks_enabled)
        self.assertFalse(any("startboot" in " ".join(c) for c in self.calls))
        with open(os.path.join(self.h.VTCONSOLE_DIR, "vtcon1", "bind")) as f:
            self.assertEqual(f.read(), "1")
        self.assertFalse(os.path.lexists(self.h.CC1_ROOT_PARENT))

    def test_boot_turns_klipperscreen_off_again(self):
        self.h.after_install(self.spec, self.log)
        self.ks_enabled = True
        self.calls.clear()
        self.h.at_boot(self.spec, self.log)
        self.assertFalse(self.ks_enabled)
        self.assertIn(["systemctl", "start", "helixscreen.service"], self.calls)


if __name__ == "__main__":
    unittest.main()
