#!/usr/bin/env python3
"""The owner's own Moonraker settings: ensure_user_conf creates
user.moonraker.conf, keeps its include on the last line of moonraker.conf
and moves what DeltaKit and FLSun didn't ship there, without changing what
Moonraker ends up with. A second run changes nothing.

Runs on Linux (WSL works) as any user, in a temporary home folder:

    python3 test/test_user_conf.py
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_rename import Base, fu  # noqa: E402

# A T1 Pro's moonraker.conf after a year of plugins and hand edits.
T1_CONF = """[server]
host: 0.0.0.0
port: 7125
klippy_uds_address: /home/pi/printer_data/comms/klippy.sock

[authorization]
trusted_clients:
    10.0.0.0/8
    127.0.0.0/8
    169.254.0.0/16
    172.16.0.0/12
    192.168.0.0/16
    FE80::/10
    ::1/128
cors_domains:
    *.lan
    *.local
    *://localhost
    *://localhost:*
    *://my.mainsail.xyz
    *://app.fluidd.xyz
    https://projects.example.net

[octoprint_compat]

[history]

[update_manager]
channel: dev
refresh_interval: 168

[update_manager mainsail]
type: web
channel: stable
repo: mainsail-crew/mainsail
path: ~/mainsail

[spoolman]
server: http://192.168.1.50:7912
sync_rate: 5


[include deltakit-updater.conf]

[include deltakit-updater-plugins.conf]


[include flsun_timelapse.conf]

[helix_print]
# HelixScreen plugin - auto-configured

[update_manager afc-software]
type: git_repo
path: ~/AFC-Klipper-Add-On
origin: https://github.com/AFCProject/AFC-Klipper-Add-On.git
managed_services: klipper
primary_branch: main
is_system_service: False
info_tags:
    desc=AFC Klipper Add On



[include lanetag-klipper.conf]

# HelixScreen Update Manager
# Added by HelixScreen installer
#~ [update_manager helixscreen]
#~ type: web
#~ # end [update_manager helixscreen]

[include pushraker-plugin.conf]

[pushraker]
# pushraker (python -m pushraker install); settings are in pushraker.conf
name: FLSUN T1 Pro

[update_manager lanetag-hub-klipper]
type: git_repo
channel: dev
path: /home/pi/lanetag-hub-klipper
origin: https://github.com/DIEHARDave/lanetag-hub-klipper.git
primary_branch: main
is_system_service: False
"""

INCLUDES = {
    "deltakit-updater.conf": "[update_manager deltakit-updater]\n"
                             "type: git_repo\npath: ~/deltakit-updater\n",
    "deltakit-updater-plugins.conf": "[update_manager deltakit-klipper]\n"
                                     "type: git_repo\n",
    "flsun_timelapse.conf": "[timelapse]\n\n[update_manager "
                            "deltakit-timelapse]\ntype: git_repo\n",
    "lanetag-klipper.conf": "[update_manager lanetag-klipper]\n"
                            "type: git_repo\n",
    "pushraker-plugin.conf": "[update_manager pushraker]\ntype: git_repo\n",
}

# FLSun's V400 moonraker.conf after DeltaKit Moonraker's install.sh.
V400_CONF = """[server]
host: 0.0.0.0
port: 7125
klippy_uds_address: /tmp/klippy_uds-1

[authorization]
trusted_clients:
    100.0.0.0/8
    10.0.0.0/8
    127.0.0.0/8
    169.254.0.0/16
    172.16.0.0/12
    192.168.0.0/16
    FE80::/10
    ::1/128
cors_domains:
    http://*.lan
    http://*.local
    https://my.mainsail.xyz
    http://my.mainsail.xyz
    https://app.fluidd.xyz
    http://app.fluidd.xyz

[database]

[file_manager]
enable_object_processing: True

[octoprint_compat]

[history]

[timelapse]

[update_manager]
channel: dev
refresh_interval: 168

[update_manager KlipperScreen]
type: git_repo
path: /home/pi/KlipperScreen2
origin:https://gitee.com/leexxiangyang/KlipperScreen.git

# Added by deltakit-moonraker: keep FLSun's service file and folders as they are.
[machine]
validate_service: False
validate_config: False

# Added by deltakit-moonraker: Mainsail in Software Update (like the T1).
[update_manager mainsail]
type: web
channel: stable
repo: mainsail-crew/mainsail
path: ~/mainsail

[include deltakit-updater.conf]
"""


def effective(path, seen=None):
    """What Moonraker ends up with: {section: {option: value}}, reading
    includes where they stand and letting later options win."""
    seen = [] if seen is None else seen
    result = {}
    with open(path) as f:
        lines, items = fu.parse_conf(f.read())
    for item in items:
        if item["kind"] == "include":
            for p in fu.include_paths(path, item["name"]):
                for sect, opts in effective(p, seen).items():
                    result.setdefault(sect, {}).update(opts)
            continue
        sect = result.setdefault(item["name"], {})
        for opt, span in item["options"].items():
            sect[opt] = fu.option_value(lines, span)
    return result


class UserConfTest(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(fu, "print_state", return_value="standby")
        p.start()
        self.addCleanup(p.stop)
        for name, text in INCLUDES.items():
            self.write(os.path.join(fu.CONFIG_DIR, name), text)

    def core(self):
        return self.read(fu.MOONRAKER_CONF)

    def user(self):
        return self.read(fu.USER_CONF)

    def run_twice(self, conf):
        self.write(fu.MOONRAKER_CONF, conf)
        before = effective(fu.MOONRAKER_CONF)
        self.assertTrue(fu.ensure_user_conf())
        after = effective(fu.MOONRAKER_CONF)
        self.assertEqual(before, after)
        core, user = self.core(), self.user()
        self.assertFalse(fu.ensure_user_conf(), "second run changed things")
        self.assertEqual((core, user), (self.core(), self.user()))
        return before

    def last_header(self, text):
        lines, items = fu.parse_conf(text)
        return lines[items[-1]["header"]].strip()

    def test_t1(self):
        before = self.run_twice(T1_CONF)
        core, user = self.core(), self.user()
        self.assertEqual(self.last_header(core),
                         "[include user.moonraker.conf]")
        # Moved
        for gone in ("[spoolman]", "[update_manager lanetag-hub-klipper]",
                     "projects.example.net"):
            self.assertNotIn(gone, core)
            self.assertIn(gone, user)
        # The whole list goes, so the user file's replaces FLSun's.
        self.assertIn("cors_domains:\n    *.lan\n", user)
        self.assertEqual(before["authorization"]["cors_domains"][-1],
                         "https://projects.example.net")
        # Stayed
        for kept in ("[server]", "[update_manager mainsail]", "[pushraker]",
                     "[helix_print]", "trusted_clients:",
                     "[update_manager afc-software]",
                     "[update_manager]\nchannel: dev",
                     "[include lanetag-klipper.conf]",
                     "#~ [update_manager helixscreen]"):
            self.assertIn(kept, core)
            self.assertNotIn(kept, user)
        self.assertTrue(os.path.isfile(fu.USER_CONF_BACKUP))
        self.assertEqual(self.read(fu.USER_CONF_BACKUP), T1_CONF)

    def test_installer_appends_below(self):
        """A plugin installer appends its include, and an update entry the
        user file already has, below the user file's include."""
        self.run_twice(T1_CONF)
        user = self.user().replace("channel: dev", "channel: stable")
        self.write(fu.USER_CONF, user)
        self.write(os.path.join(fu.CONFIG_DIR, "new.conf"),
                   "[update_manager new]\ntype: git_repo\n")
        core = self.core() + (
            "\n[include new.conf]\n\n[update_manager lanetag-hub-klipper]\n"
            "type: git_repo\nchannel: dev\npath: /home/pi/lanetag-hub-"
            "klipper\n")
        before = self.run_twice(core)
        self.assertEqual(
            before["update_manager lanetag-hub-klipper"]["channel"],
            ("dev",))
        self.assertEqual(self.last_header(self.core()),
                         "[include user.moonraker.conf]")
        self.assertIn("[include new.conf]", self.core())
        self.assertEqual(self.user().count(
            "[update_manager lanetag-hub-klipper]"), 1)

    def test_ensure_include_goes_above(self):
        self.run_twice(T1_CONF)
        text = fu.add_include(self.core(), "[include x.conf]")
        self.assertEqual(self.last_header(text),
                         "[include user.moonraker.conf]")
        self.assertLess(text.index("[include x.conf]"),
                        text.index("[include user.moonraker.conf]"))

    def test_option_set_later_stays(self):
        """An option a later include sets never counted: left alone."""
        self.write(os.path.join(fu.CONFIG_DIR, "lanetag-klipper.conf"),
                   "[spoolman]\nserver: http://other:7912\n")
        self.run_twice(T1_CONF)
        self.assertIn("server: http://192.168.1.50:7912", self.core())
        self.assertIn("sync_rate: 5", self.user())

    def test_empty_section_moves(self):
        self.run_twice(T1_CONF.replace("[history]\n",
                                       "[history]\n\n[zeroconf]\n"))
        self.assertNotIn("[zeroconf]", self.core())
        self.assertIn("[zeroconf]", self.user())

    def test_option_added_to_core_section(self):
        self.run_twice(T1_CONF.replace(
            "port: 7125\n", "port: 7125\nmax_upload_size: 1024\n"))
        self.assertNotIn("max_upload_size", self.core())
        self.assertIn("[server]\nmax_upload_size: 1024\n", self.user())

    def test_user_file_not_included_yet(self):
        """A user file that wasn't included never counted: moonraker.conf's
        values replace its own."""
        self.write(fu.USER_CONF, "[spoolman]\nserver: http://old:7912\n")
        self.write(fu.MOONRAKER_CONF, T1_CONF)
        before = effective(fu.MOONRAKER_CONF)
        fu.ensure_user_conf()
        self.assertEqual(before, effective(fu.MOONRAKER_CONF))
        self.assertIn("server: http://192.168.1.50:7912", self.user())
        self.assertNotIn("http://old", self.user())

    def test_v400_nothing_to_move(self):
        self.write(fu.LEGACY_MARKER, "# marker\nmoonraker\n")
        before = self.run_twice(V400_CONF)
        core = self.core()
        self.assertEqual(core.replace("\n\n[include user.moonraker.conf]",
                                      ""), V400_CONF)
        self.assertEqual(before, effective(fu.MOONRAKER_CONF))

    def test_v400_cors_reset_to_v400_list(self):
        self.write(fu.LEGACY_MARKER, "# marker\nmoonraker\n")
        self.run_twice(V400_CONF.replace("    http://app.fluidd.xyz\n",
                                         "    http://app.fluidd.xyz\n"
                                         "    http://my.host\n"))
        self.assertIn("    http://app.fluidd.xyz\n\n[database]",
                      self.core())
        self.assertIn("http://my.host", self.user())

    def test_installer_section_recorded_and_kept(self):
        """A section an installer the Updater runs adds is that plugin's:
        it stays in moonraker.conf, and is forgotten once its uninstaller
        takes it away."""
        self.write(fu.MOONRAKER_CONF, T1_CONF)
        p = {"name": "deltakit-foo"}
        state = fu.load_state()
        with mock.patch.object(fu, "log"):
            with fu.watch_conf(p, state):
                self.write(fu.MOONRAKER_CONF, self.core()
                           + "\n[foo_component]\nmode: fast\n")
        self.assertEqual(fu.load_state()["conf_owners"],
                         {"foo_component": "deltakit-foo"})
        self.run_twice(self.core())
        self.assertIn("[foo_component]\nmode: fast", self.core())
        self.assertNotIn("foo_component", self.user())
        # The uninstaller removes it; the record goes at the next run.
        self.write(fu.MOONRAKER_CONF,
                   self.core().replace("[foo_component]\nmode: fast\n", ""))
        fu.ensure_user_conf()
        self.assertEqual(fu.load_state()["conf_owners"], {})

    def test_hand_added_section_still_moves(self):
        """Nothing recorded: a section added outside the Updater's
        installers is the owner's."""
        self.write(fu.MOONRAKER_CONF, T1_CONF)
        state = fu.load_state()
        with mock.patch.object(fu, "log"):
            with fu.watch_conf({"name": "deltakit-foo"}, state):
                pass
        self.assertNotIn("conf_owners", fu.load_state())
        self.run_twice(T1_CONF.replace("[history]\n",
                                       "[history]\n\n[power bed]\n"
                                       "type: gpio\n"))
        self.assertIn("[power bed]", self.user())

    def test_printing_waits(self):
        self.write(fu.MOONRAKER_CONF, T1_CONF)
        with mock.patch.object(fu, "print_state", return_value="printing"):
            self.assertFalse(fu.ensure_user_conf())
        self.assertEqual(self.core(), T1_CONF)


if __name__ == "__main__":
    unittest.main()
