#!/usr/bin/env python3
"""The rename to DeltaKit, Phase 2: the Updater moves itself from its
FLSUN_Updater names to its DeltaKit ones (move_self, rename_self,
ensure_units, ensure_component, ensure_include, ensure_macros), and a
second run changes nothing.

Runs on Linux (WSL works) as any user, in a temporary home folder:

    python3 test/test_self_rename.py
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_rename import HOME, Base, fu  # noqa: E402

OLD_CONF = """# FLSUN_Updater - Moonraker settings
# install.sh copies this file to ~/printer_data/config/flsun_updater.conf
# once and never overwrites it.

[update_manager flsun_updater]
type: git_repo
channel: dev
primary_branch: main
path: ~/FLSUN_Updater
origin: https://github.com/DIEHARDave/deltakit-updater.git
# Restarting the service after an update adds newly listed plugins to
# flsun_plugins.cfg.
managed_services: flsun_updater
"""

MOONRAKER_CONF = """[server]
host: 0.0.0.0

[include flsun_updater.conf]

[include flsun_updater_plugins.conf]
"""


class SelfBase(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(fu, "_moonraker_restart", False)
        p.start()
        self.addCleanup(p.stop)

    def conf(self, name):
        return os.path.join(fu.CONFIG_DIR, name)


class RenameSelf(SelfBase):
    def setUp(self):
        super().setUp()
        self.write(fu.SELF_CONF_OLD, OLD_CONF)
        self.write(fu.MOONRAKER_CONF, MOONRAKER_CONF)
        self.write(fu.ASVC, "klipper\nmoonraker\nflsun_updater")
        self.write(fu.SELECTION_OLD, "[plugins]\nbar: yes\n")
        self.write(fu.STATE_OLD, '{"installed": {"bar": {}}}\n')
        self.write(os.path.join(fu.STAGING_OLD, "x.zip"), "zip")

    def test_moves_everything(self):
        fu.rename_self()
        text = self.read(fu.SELF_CONF)
        self.assertIn("[update_manager deltakit-updater]\n", text)
        self.assertIn("\npath: ~/deltakit-updater\n", text)
        self.assertIn("\nmanaged_services: deltakit-updater\n", text)
        self.assertIn("\nchannel: dev\n", text)   # kept
        self.assertIn("# DeltaKit Updater - Moonraker settings", text)
        self.assertIn("# deltakit_plugins.cfg.", text)
        self.assertFalse(os.path.exists(fu.SELF_CONF_OLD))
        mr = self.read(fu.MOONRAKER_CONF)
        self.assertIn("[include deltakit-updater.conf]", mr)
        self.assertNotIn("[include flsun_updater.conf]", mr)
        # sync_plugins moves this one, after writing the new file.
        self.assertIn("[include flsun_updater_plugins.conf]", mr)
        self.assertEqual(self.read(fu.ASVC),
                         "klipper\nmoonraker\ndeltakit-updater\n")
        self.assertEqual(self.read(fu.SELECTION_NEW), "[plugins]\nbar: yes\n")
        self.assertEqual(self.read(fu.SELECTION_OLD), fu.SELECTION_NOTE)
        self.assertEqual(fu.selection_file(), fu.SELECTION_NEW)
        self.assertFalse(os.path.exists(fu.STATE_OLD))
        self.assertIn("bar", fu.load_state()["installed"])
        self.assertTrue(os.path.isfile(os.path.join(fu.STAGING, "x.zip")))
        self.assertTrue(os.path.islink(fu.STAGING_OLD))
        self.assertTrue(fu._moonraker_restart)

    def test_second_run_changes_nothing(self):
        fu.rename_self()
        files = {p: self.read(p) for p in (
            fu.SELF_CONF, fu.MOONRAKER_CONF, fu.ASVC, fu.SELECTION_NEW,
            fu.SELECTION_OLD, fu.STATE)}
        fu._moonraker_restart = False
        fu.rename_self()
        self.assertFalse(fu._moonraker_restart)
        for path, text in files.items():
            self.assertEqual(self.read(path), text, path)

    def test_cut_short_after_the_new_conf(self):
        # A power cut after writing the new file, before the include.
        self.write(fu.SELF_CONF, fu.self_conf_text(OLD_CONF))
        fu.rename_self()
        self.assertFalse(os.path.exists(fu.SELF_CONF_OLD))
        self.assertIn("[include deltakit-updater.conf]",
                      self.read(fu.MOONRAKER_CONF))

    def test_old_include_next_to_new_one_goes(self):
        self.write(fu.MOONRAKER_CONF, MOONRAKER_CONF
                   + "[include deltakit-updater.conf]\n")
        fu.rename_self()
        mr = self.read(fu.MOONRAKER_CONF)
        self.assertEqual(mr.count("[include deltakit-updater.conf]"), 1)
        self.assertNotIn("[include flsun_updater.conf]", mr)

    def test_new_staging_already_there(self):
        os.makedirs(fu.STAGING)
        fu.rename_self()
        self.assertFalse(os.path.lexists(fu.STAGING_OLD))

    def test_fresh_install_asvc(self):
        os.remove(fu.SELF_CONF_OLD)
        self.write(fu.SELF_CONF, "")
        self.write(fu.ASVC, "klipper\nmoonraker\n")
        self.assertTrue(fu.fix_asvc())
        self.assertEqual(self.read(fu.ASVC),
                         "klipper\nmoonraker\ndeltakit-updater\n")
        self.assertFalse(fu.fix_asvc())


class MoveSelf(SelfBase):
    def test_moves_and_links(self):
        self.write(os.path.join(fu.SELF_OLD_DIR, "deltakit_updater.py"), "")
        with mock.patch.object(fu, "REPO_DIR", fu.SELF_OLD_DIR):
            self.assertTrue(fu.move_self())
        self.assertTrue(os.path.isfile(
            os.path.join(fu.SELF_DIR, "deltakit_updater.py")))
        self.assertEqual(os.path.realpath(fu.SELF_OLD_DIR), fu.SELF_DIR)

    def test_already_moved(self):
        os.makedirs(fu.SELF_DIR)
        os.symlink(fu.SELF_DIR, fu.SELF_OLD_DIR)
        with mock.patch.object(fu, "REPO_DIR", fu.SELF_DIR):
            self.assertFalse(fu.move_self())

    def test_both_exist(self):
        os.makedirs(fu.SELF_DIR)
        os.makedirs(fu.SELF_OLD_DIR)
        with mock.patch.object(fu, "REPO_DIR", fu.SELF_OLD_DIR):
            self.assertFalse(fu.move_self())
        self.assertFalse(os.path.islink(fu.SELF_OLD_DIR))


class Component(SelfBase):
    def setUp(self):
        super().setUp()
        os.makedirs(fu.COMPONENTS_DIR)
        os.symlink(os.path.join(fu.REPO_DIR, "moonraker", "flsun_plugins.py"),
                   fu.COMPONENT_LINK_OLD)

    def test_new_link_old_one_gone(self):
        self.assertTrue(fu.ensure_component())
        self.assertEqual(os.path.realpath(fu.COMPONENT_LINK), fu.COMPONENT_SRC)
        self.assertFalse(os.path.lexists(fu.COMPONENT_LINK_OLD))
        self.assertFalse(fu.ensure_component())

    def test_generated_section(self):
        fu.write_update_entries([], {"installed": {}}, {})
        self.assertIn("\n[deltakit]\n", self.read(fu.GENERATED))

    def test_old_generated_is_not_an_own_entry(self):
        # On the first run after the rename the old generated file still
        # lists the plugins' entries; they are copies, so they must still
        # be written to the new file (seen on the T1 2026-12-13).
        self.write(fu.GENERATED_OLD, "[update_manager foo]\ntype: git_repo\n")
        self.assertIsNone(fu.own_update_file("foo"))


class Include(SelfBase):
    def test_generated_include(self):
        self.write(fu.MOONRAKER_CONF, MOONRAKER_CONF)
        self.write(fu.GENERATED_OLD, "[flsun_plugins]\n")
        self.write(fu.GENERATED, "[deltakit]\n")
        self.assertTrue(fu.ensure_include())
        mr = self.read(fu.MOONRAKER_CONF)
        self.assertIn("\n[include deltakit-updater-plugins.conf]\n", mr)
        self.assertNotIn("flsun_updater_plugins", mr)
        self.assertFalse(os.path.exists(fu.GENERATED_OLD))
        self.assertFalse(fu.ensure_include())


class Macros(SelfBase):
    def setUp(self):
        super().setUp()
        self.write(fu.PRINTER_CFG, "[include flsun_updater_macros.cfg]\n"
                   "[include other.cfg]\n")
        os.symlink(os.path.join(fu.REPO_DIR, "klipper",
                                "flsun_updater_macros.cfg"),
                   fu.MACROS_LINK_OLD)
        self.includes = self.conf("flsun_klipper_includes.cfg")
        self.write(self.includes, "[include flsun_updater_macros.cfg]\n")
        p = mock.patch.object(fu, "macros_missing", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def test_include_renamed_old_link_kept_while_included(self):
        self.assertTrue(fu.ensure_macros())
        self.assertEqual(self.read(fu.PRINTER_CFG),
                         "[include deltakit-updater-macros.cfg]\n"
                         "[include other.cfg]\n")
        self.assertEqual(os.path.realpath(fu.MACROS_LINK), fu.MACROS_SRC)
        # DeltaKit Klipper's copy still names it until Klipper starts.
        self.assertTrue(os.path.islink(fu.MACROS_LINK_OLD))
        self.assertTrue(os.path.isfile(fu.MACROS_LINK_OLD))
        self.write(self.includes, "[include deltakit-updater-macros.cfg]\n")
        self.assertFalse(fu.ensure_macros())
        self.assertFalse(os.path.lexists(fu.MACROS_LINK_OLD))


class Units(SelfBase):
    def setUp(self):
        super().setUp()
        self.etc = os.path.join(HOME, "etc")
        units = [(u, self.etc + d, m) for u, d, m in fu.UNITS]
        self.old = [self.etc + u for u in fu.UNITS_OLD]
        for path in self.old:
            self.write(path, "old\n")
        for p in (mock.patch.object(fu, "UNITS", units),
                  mock.patch.object(fu, "UNITS_OLD", self.old),
                  mock.patch.object(fu, "SYSTEMD", self.etc + fu.SYSTEMD),
                  mock.patch.object(fu, "SELF_DIR", fu.REPO_DIR),
                  mock.patch.object(fu.subprocess, "call", return_value=1)):
            p.start()
            self.addCleanup(p.stop)

    def test_old_units_go_new_ones_enabled(self):
        fu.ensure_units()
        for path in self.old:
            self.assertFalse(os.path.exists(path), path)
        calls = [c.args[0] for c in fu.subprocess.call.call_args_list]
        self.assertIn(["systemctl", "disable", "--now", "-q",
                       "flsun_updater.path"], calls)
        # Never stopped: it may be the one running.
        self.assertIn(["systemctl", "disable", "-q", "flsun_updater.service"],
                      calls)
        self.assertNotIn(["systemctl", "disable", "--now", "-q",
                          "flsun_updater.service"], calls)
        for unit in fu.UNITS_ENABLED:
            self.assertIn(["systemctl", "enable", "-q", unit], calls)
        self.assertIn(["systemctl", "restart", "deltakit-updater.path"], calls)

    def test_alias_link_is_left(self):
        service = fu.SYSTEMD + "/flsun_updater.service"   # patched
        os.remove(service)
        os.symlink(fu.SYSTEMD + "/deltakit-updater.service", service)
        fu.remove_old_units()
        self.assertTrue(os.path.islink(service))

    def test_not_from_the_old_folder(self):
        with mock.patch.object(fu, "SELF_DIR", "/elsewhere"):
            fu.ensure_units()
        for path in self.old:
            self.assertTrue(os.path.exists(path), path)


class Recovery(SelfBase):
    def test_either_name(self):
        stick = os.path.join(HOME, "stick")
        for name, prefix in (("deltakit_recovery.cfg", "deltakit_"),
                             ("FLSUN_RECOVERY.CFG", "flsun_")):
            self.write(os.path.join(stick, name), "[plugins]\n")
            with mock.patch.object(fu, "usb_mounts",
                                   return_value=[("/dev/sda1", stick, False)]):
                found = fu.find_recovery_files()
            self.assertEqual(found, [os.path.join(stick, name)])
            self.assertEqual(fu.recovery_name(found[0], fu.RESTORE_DIR),
                             prefix + "restore")
            os.remove(found[0])


if __name__ == "__main__":
    import shutil
    try:
        unittest.main()
    finally:
        shutil.rmtree(HOME, ignore_errors=True)
