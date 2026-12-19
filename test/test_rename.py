#!/usr/bin/env python3
"""The rename to DeltaKit. Phase 1: registry options as deltakit_* or
flsun_*, plugins renamed on the printer (deltakit_former_name,
deltakit_former_path) moved without a reinstall, the choices file under
either name, and the Moonraker component's old names and endpoints.

Runs on Linux (WSL works) as any user, in a temporary home folder:

    python3 test/test_rename.py
"""

import importlib.util
import os
import pwd
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = tempfile.mkdtemp(prefix="deltakit-home-")
_me = pwd.getpwuid(os.getuid())
FAKE_PI = pwd.struct_passwd(("pi", "x", _me.pw_uid, _me.pw_gid, "", HOME,
                             "/bin/bash"))


def load_updater():
    with mock.patch("pwd.getpwnam", return_value=FAKE_PI):
        spec = importlib.util.spec_from_file_location(
            "deltakit_updater", os.path.join(REPO, "deltakit_updater.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def load_component():
    """moonraker/deltakit.py with stand-ins for Moonraker's modules."""
    pkg = types.ModuleType("mrstub")
    pkg.__path__ = []
    um = types.ModuleType("mrstub.update_manager")
    um.__path__ = []
    common = types.ModuleType("mrstub.update_manager.common")
    common.Channel = type("Channel", (), {})
    net = types.ModuleType("mrstub.update_manager.net_deploy")
    net.NetDeploy = type("NetDeploy", (), {})
    for m in (pkg, um, common, net):
        sys.modules[m.__name__] = m
    spec = importlib.util.spec_from_file_location(
        "mrstub.deltakit", os.path.join(REPO, "moonraker", "deltakit.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


fu = load_updater()
comp = load_component()

REGISTRY = """
[update_manager deltakit-foo]
type: git_repo
path: ~/deltakit-foo
origin: https://github.com/example/deltakit-foo.git
primary_branch: main
deltakit_title: DeltaKit Foo
flsun_description: The foo plugin
deltakit_former_name: flsun_foo
deltakit_former_path: ~/FLSUN_foo

[update_manager bar]
type: git_repo
path: ~/bar
origin: https://github.com/example/bar.git
flsun_title: Bar
"""


class Base(unittest.TestCase):
    def setUp(self):
        for name in os.listdir(HOME):
            path = os.path.join(HOME, name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
        os.makedirs(fu.CONFIG_DIR)
        self.registry = os.path.join(HOME, "registry.conf")
        self.write(self.registry, REGISTRY)
        patches = [
            mock.patch.object(fu, "REGISTRY", self.registry),
            mock.patch.object(fu, "print_state", return_value=None),
            mock.patch.object(fu, "restart_service"),
            mock.patch.object(fu, "log"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def write(path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    @staticmethod
    def read(path):
        with open(path) as f:
            return f.read()

    def plugin(self, name):
        return next(p for p in fu.load_registry() if p["name"] == name)


class Registry(Base):
    def test_options_either_prefix(self):
        foo = self.plugin("deltakit-foo")
        self.assertEqual(foo["title"], "DeltaKit Foo")
        self.assertEqual(foo["description"], "The foo plugin")
        self.assertEqual(foo["former_names"], ["flsun_foo"])
        self.assertEqual(foo["former_paths"], [os.path.join(HOME, "FLSUN_foo")])
        self.assertEqual(self.plugin("bar")["title"], "Bar")

    def test_moonraker_gets_neither_prefix(self):
        keys = [k for k, _ in self.plugin("deltakit-foo")["moonraker"]]
        self.assertFalse([k for k in keys if k.startswith(("flsun_", "deltakit_"))])
        self.assertIn("origin", keys)

    def test_deltakit_wins_over_flsun(self):
        self.write(self.registry, REGISTRY.replace(
            "deltakit_title: DeltaKit Foo",
            "deltakit_title: DeltaKit Foo\nflsun_title: Old Foo"))
        self.assertEqual(self.plugin("deltakit-foo")["title"], "DeltaKit Foo")

    def test_bad_former_entries_are_skipped(self):
        for old, bad in (
                ("deltakit_former_path: ~/FLSUN_foo",
                 "deltakit_former_path: ~/deltakit-foo"),   # = path
                ("deltakit_former_path: ~/FLSUN_foo",
                 "deltakit_former_path: /etc/foo"),         # outside home
                ("deltakit_former_name: flsun_foo",
                 "deltakit_former_name: Bad!")):
            self.write(self.registry, REGISTRY.replace(old, bad))
            names = [p["name"] for p in fu.load_registry()]
            self.assertNotIn("deltakit-foo", names, bad)

    def test_updater_never_listed(self):
        self.write(self.registry, REGISTRY + """
[update_manager deltakit-updater]
type: git_repo
path: ~/deltakit-updater
origin: https://github.com/DIEHARDave/deltakit-updater.git
""")
        self.assertNotIn("deltakit-updater",
                         [p["name"] for p in fu.load_registry()])


class RenameMove(Base):
    def setUp(self):
        super().setUp()
        self.old = os.path.join(HOME, "FLSUN_foo")
        self.new = os.path.join(HOME, "deltakit-foo")
        self.write(os.path.join(self.old, "install.sh"), "#!/bin/sh\n")
        fu.save_state({"installed": {"flsun_foo": {"installed_at": 1},
                                     "bar": {"installed_at": 2}}})
        self.entry = os.path.join(fu.CONFIG_DIR, "foo.conf")
        self.write(self.entry, "[update_manager flsun_foo]\ntype: git_repo\n"
                   "path: ~/FLSUN_foo\norigin: https://github.com/example/"
                   "deltakit-foo.git\n\n[update_manager other]\npath: ~/FLSUN_foo\n")

    def test_moves_folder_state_and_entry(self):
        fu.fix_renamed_plugins()
        self.assertTrue(os.path.isfile(os.path.join(self.new, "install.sh")))
        self.assertTrue(os.path.islink(self.old))
        self.assertEqual(os.path.realpath(self.old), self.new)
        installed = fu.load_state()["installed"]
        self.assertEqual(installed["deltakit-foo"], {"installed_at": 1})
        self.assertNotIn("flsun_foo", installed)
        text = self.read(self.entry)
        self.assertIn("[update_manager deltakit-foo]\ntype: git_repo\n"
                      "path: ~/deltakit-foo\n", text)
        # Another section's path is not ours to change.
        self.assertIn("[update_manager other]\npath: ~/FLSUN_foo\n", text)
        fu.restart_service.assert_called_once_with("moonraker")

    def test_second_run_changes_nothing(self):
        fu.fix_renamed_plugins()
        fu.restart_service.reset_mock()
        text = self.read(self.entry)
        fu.fix_renamed_plugins()
        fu.restart_service.assert_not_called()
        self.assertEqual(self.read(self.entry), text)
        self.assertTrue(os.path.islink(self.old))

    def test_both_folders_exist(self):
        os.makedirs(self.new)
        fu.fix_renamed_plugins()
        self.assertFalse(os.path.islink(self.old))
        self.assertTrue(os.path.isfile(os.path.join(self.old, "install.sh")))

    def test_not_during_a_print(self):
        fu.print_state.return_value = "printing"
        fu.fix_renamed_plugins()
        self.assertFalse(os.path.islink(self.old))
        self.assertIn("flsun_foo", fu.load_state()["installed"])

    def test_linked_entry_left_for_the_plugin(self):
        repo_conf = os.path.join(self.old, "foo.conf")
        self.write(repo_conf, "[update_manager flsun_foo]\npath: ~/FLSUN_foo\n")
        os.remove(self.entry)
        os.symlink(repo_conf, self.entry)
        fu.fix_renamed_plugins()
        self.assertIn("[update_manager flsun_foo]", self.read(self.entry))

    def test_entry_already_renamed(self):
        self.write(self.entry, "[update_manager deltakit-foo]\npath: ~/deltakit-foo\n"
                   "\n#[update_manager flsun_foo]\n#path: ~/FLSUN_foo\n")
        before = self.read(self.entry)
        fu.fix_renamed_plugins()
        self.assertEqual(self.read(self.entry), before)


class Choices(Base):
    def setUp(self):
        super().setUp()
        for name in ("deltakit-foo", "bar"):
            os.makedirs(os.path.join(HOME, name, ".git"))
        fu.save_state({"installed": {"deltakit-foo": {}, "bar": {}}})
        for name in ("install_plugin", "remove_plugin", "wait_moonraker",
                     "wait_until_idle", "ensure_component", "ensure_include",
                     "ensure_macros", "write_update_entries"):
            p = mock.patch.object(fu, name, return_value=False)
            p.start()
            self.addCleanup(p.stop)

    def test_selection_file(self):
        self.assertEqual(fu.selection_file(), fu.SELECTION_NEW)
        self.write(fu.SELECTION_OLD, "[plugins]\n")
        self.assertEqual(fu.selection_file(), fu.SELECTION_OLD)
        self.write(fu.SELECTION_OLD, fu.SELECTION_NOTE)
        self.assertEqual(fu.selection_file(), fu.SELECTION_NEW)
        self.write(fu.SELECTION_OLD, "[plugins]\n")
        self.write(fu.SELECTION_NEW, "")
        self.assertEqual(fu.selection_file(), fu.SELECTION_NEW)

    def test_old_names_carry_over(self):
        self.write(fu.SELECTION_OLD, "[plugins]\nflsun_foo: yes\nbar: yes\n"
                   "\n[updates]\nflsun_foo: no\nbar: yes\n")
        fu.sync_plugins()
        text = self.read(fu.SELECTION_OLD)
        self.assertNotIn("flsun_foo", text)
        self.assertIn("\ndeltakit-foo: yes\n", text)
        updates = text.split("[updates]", 1)[1]
        self.assertIn("deltakit-foo: no", updates)
        fu.install_plugin.assert_not_called()
        fu.remove_plugin.assert_not_called()

    def test_new_name_wins(self):
        self.write(fu.SELECTION_OLD, "[plugins]\nflsun_foo: yes\n"
                   "deltakit-foo: no\nbar: yes\n")
        fu.sync_plugins()
        self.assertIn("\ndeltakit-foo: no\n", self.read(fu.SELECTION_OLD))
        fu.remove_plugin.assert_called_once()

    def test_new_file_used_once_it_exists(self):
        self.write(fu.SELECTION_OLD, "[plugins]\nbar: yes\n")
        self.write(fu.SELECTION_NEW, "[plugins]\nbar: no\ndeltakit-foo: yes\n")
        fu.sync_plugins()
        self.assertIn("\nbar: no\n", self.read(fu.SELECTION_NEW))
        self.assertEqual(self.read(fu.SELECTION_OLD), "[plugins]\nbar: yes\n")


class OwnEntry(Base):
    def test_linked_entry_under_old_name_is_not_copied_again(self):
        os.makedirs(os.path.join(HOME, "deltakit-foo", ".git"))
        state = {"installed": {"deltakit-foo": {}}}
        repo_conf = os.path.join(HOME, "deltakit-foo", "foo.conf")
        self.write(repo_conf, "[update_manager flsun_foo]\npath: ~/FLSUN_foo\n")
        os.symlink(repo_conf, os.path.join(fu.CONFIG_DIR, "foo.conf"))
        plugins = fu.load_registry()
        fu.write_update_entries(plugins, state, {})
        self.assertNotIn("deltakit-foo", self.read(fu.GENERATED))


class ComponentReload(Base):
    def test_moonraker_started_from_proc(self):
        res = mock.Mock(stdout="%d\n" % os.getpid())
        with mock.patch.object(fu.subprocess, "run", return_value=res):
            started = fu.moonraker_started()
        # This test's own process: started before now, not long ago.
        self.assertLess(started, fu.time.time() + 1)
        self.assertGreater(started, fu.time.time() - 600)

    def test_not_running(self):
        res = mock.Mock(stdout="0\n")
        with mock.patch.object(fu.subprocess, "run", return_value=res):
            self.assertIsNone(fu.moonraker_started())
            self.assertFalse(fu.component_outdated())

    def test_outdated(self):
        mtime = os.path.getmtime(fu.COMPONENT_SRC)
        with mock.patch.object(fu, "moonraker_started", return_value=mtime - 60):
            self.assertTrue(fu.component_outdated())
        with mock.patch.object(fu, "moonraker_started", return_value=mtime + 60):
            self.assertFalse(fu.component_outdated())

    def sync(self, state):
        self.write(fu.SELECTION_OLD, "[plugins]\n")
        names = ("install_plugin", "remove_plugin", "wait_moonraker",
                 "wait_until_idle", "ensure_component", "ensure_include",
                 "ensure_macros", "write_update_entries")
        with mock.patch.multiple(fu, **{n: mock.DEFAULT for n in names}) as m, \
                mock.patch.object(fu, "component_outdated", return_value=True):
            for n in names:
                m[n].return_value = False
            fu.print_state.return_value = state
            fu.sync_plugins()

    def test_restarts_moonraker_when_idle(self):
        self.sync("standby")
        fu.restart_service.assert_called_once_with("moonraker")

    def test_waits_during_a_print(self):
        self.sync("printing")
        fu.restart_service.assert_not_called()


class Component(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        registry = os.path.join(self.dir, "registry.conf")
        with open(registry, "w") as f:
            f.write(REGISTRY)
        self.old = os.path.join(self.dir, "flsun_plugins.cfg")
        self.new = os.path.join(self.dir, "deltakit_plugins.cfg")
        import pathlib
        for name, value in (("REGISTRY", pathlib.Path(registry)),
                            ("SELECTION_OLD", pathlib.Path(self.old)),
                            ("SELECTION_NEW", pathlib.Path(self.new))):
            p = mock.patch.object(comp, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.c = comp.DeltaKitPlugins.__new__(comp.DeltaKitPlugins)

    def test_former_names(self):
        self.assertEqual(comp.former_names(), {"flsun_foo": "deltakit-foo"})

    def test_enable_by_old_name(self):
        with open(self.old, "w") as f:
            f.write("[plugins]\n# DeltaKit Foo: x\n# url\ndeltakit-foo: no\n")
        changed, msg = self.c._set_choice("flsun_foo", True)
        self.assertTrue(changed)
        with open(self.old) as f:
            self.assertIn("deltakit-foo: yes", f.read())
        self.assertIn("deltakit-foo", msg)

    def test_unknown_name(self):
        with open(self.old, "w") as f:
            f.write("[plugins]\ndeltakit-foo: no\n")
        with self.assertRaises(ValueError):
            self.c._set_choice("nope", True)

    def test_new_file_wins(self):
        with open(self.old, "w") as f:
            f.write("[plugins]\nbar: no\n")
        with open(self.new, "w") as f:
            f.write("[plugins]\nbar: no\n")
        self.c._set_choice("bar", True)
        with open(self.new) as f:
            self.assertIn("bar: yes", f.read())
        with open(self.old) as f:
            self.assertIn("bar: no", f.read())

    def test_both_endpoint_paths_and_method_names(self):
        server = mock.Mock()
        server.load_component.return_value = None
        config = mock.Mock()
        config.get_server.return_value = server
        with mock.patch.object(comp.DeltaKitPlugins, "_register_endpoint") as ep:
            comp.DeltaKitPlugins(config)
        paths = {c.args[0] for c in ep.call_args_list}
        for name in ("list", "set", "github"):
            self.assertIn("/server/deltakit/" + name, paths)
            self.assertIn("/server/flsun_plugins/" + name, paths)
        methods = {c.args[0] for c in server.register_remote_method.call_args_list}
        for name in ("plugin_set", "plugin_menu", "update_all", "web"):
            self.assertIn("flsun_" + name, methods)
            self.assertIn("deltakit_" + name, methods)


class MoonrakerExclude(Base):
    """~/moonraker/.git/info/exclude: written as root, owned like its folder."""

    def setUp(self):
        super().setUp()
        self.info = os.path.dirname(fu.MOONRAKER_GIT_EXCLUDE)
        os.makedirs(self.info)

    def owners(self, folder, file):
        real = os.stat

        def fake(path, *a, **kw):
            st = real(path, *a, **kw)
            uid, gid = folder if path == self.info else file \
                if path == fu.MOONRAKER_GIT_EXCLUDE else (st.st_uid, st.st_gid)
            return os.stat_result((st.st_mode, st.st_ino, st.st_dev,
                                   st.st_nlink, uid, gid) + tuple(st)[6:])
        return mock.patch.object(fu.os, "stat", side_effect=fake)

    def test_lines(self):
        self.write(fu.MOONRAKER_GIT_EXCLUDE,
                   "# keep\n" + fu.COMPONENT_REL_OLD + "\n")
        with mock.patch.object(fu.os, "chown"):
            fu.exclude_component()
        self.assertEqual(self.read(fu.MOONRAKER_GIT_EXCLUDE),
                         "# keep\n" + fu.COMPONENT_REL + "\n")

    def test_root_owned_file_gets_the_folders_owner(self):
        # Already correct lines, but left as root's by an earlier version
        self.write(fu.MOONRAKER_GIT_EXCLUDE, fu.COMPONENT_REL + "\n")
        with self.owners((1000, 1000), (0, 0)), \
                mock.patch.object(fu.os, "chown") as chown:
            fu.exclude_component()
        chown.assert_called_once_with(fu.MOONRAKER_GIT_EXCLUDE, 1000, 1000)

    def test_new_file_gets_the_folders_owner(self):
        with self.owners((1000, 1000), (0, 0)), \
                mock.patch.object(fu.os, "chown") as chown:
            fu.exclude_component()
        self.assertEqual(self.read(fu.MOONRAKER_GIT_EXCLUDE),
                         fu.COMPONENT_REL + "\n")
        chown.assert_called_once_with(fu.MOONRAKER_GIT_EXCLUDE, 1000, 1000)

    def test_same_owner_left_alone(self):
        self.write(fu.MOONRAKER_GIT_EXCLUDE, fu.COMPONENT_REL + "\n")
        with self.owners((1000, 1000), (1000, 1000)), \
                mock.patch.object(fu.os, "chown") as chown:
            fu.exclude_component()
        chown.assert_not_called()


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        shutil.rmtree(HOME, ignore_errors=True)
