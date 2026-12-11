#!/usr/bin/env python3
"""Printer models: printer_model() tells the T1s, S1s and the V400 apart,
and a registry entry's deltakit_models keeps a plugin off the printers it
isn't for (listed there only while installed, so it can be turned off).

Runs on Linux (WSL works) as any user, in a temporary home folder:

    python3 test/test_models.py
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_rename import HOME, Base, fu  # noqa: E402

REGISTRY = """
[update_manager anywhere]
type: git_repo
path: ~/anywhere
origin: https://github.com/example/anywhere.git
flsun_title: Anywhere

[update_manager t1only]
type: git_repo
path: ~/t1only
origin: https://github.com/example/t1only.git
deltakit_models: t1 s1
flsun_title: T1 only
"""

V400_CFG = os.path.join(HOME, "klipper_config", "printer_1", "printername.cfg")


class Model(Base):
    def test_t1_has_neither_file(self):
        self.assertEqual(fu.printer_model(), "t1")

    def test_s1_product_ini(self):
        self.write(fu.PRODUCT_INI, "[General]\nProductType=S1Pro\n")
        self.assertEqual(fu.printer_model(), "s1")

    def test_t1_product_ini(self):
        self.write(fu.PRODUCT_INI, "[General]\nProductType=T1Pro\n")
        self.assertEqual(fu.printer_model(), "t1")

    def test_v400_old_layout(self):
        self.write(V400_CFG, '"Flsun-V400"\n')
        self.assertEqual(fu.printer_model(), "v400")

    def test_v400_through_printer_data(self):
        self.write(os.path.join(fu.CONFIG_DIR, "printername.cfg"),
                   '"Flsun-V400"\n')
        self.assertEqual(fu.printer_model(), "v400")

    def test_other_printer_name(self):
        self.write(V400_CFG, '"Flsun-SR"\n')
        self.assertEqual(fu.printer_model(), "t1")


class Registry(Base):
    def setUp(self):
        super().setUp()
        self.write(self.registry, REGISTRY)

    def test_models_read(self):
        models = {p["name"]: p["models"] for p in fu.load_registry()}
        self.assertEqual(models, {"anywhere": [], "t1only": ["t1", "s1"]})

    def test_unknown_model_skips_entry(self):
        self.write(self.registry, REGISTRY.replace("t1 s1", "t1 k1"))
        names = [p["name"] for p in fu.load_registry()]
        self.assertEqual(names, ["anywhere"])


class Sync(Base):
    def setUp(self):
        super().setUp()
        self.write(self.registry, REGISTRY)
        fu.save_state({"installed": {}})
        for name in ("install_plugin", "remove_plugin", "wait_moonraker",
                     "wait_until_idle", "ensure_component", "ensure_include",
                     "ensure_macros", "write_update_entries"):
            p = mock.patch.object(fu, name, return_value=False)
            p.start()
            self.addCleanup(p.stop)

    def installed(self):
        return sorted(c.args[0]["name"]
                      for c in fu.install_plugin.call_args_list)

    def test_t1_lists_both(self):
        self.write(fu.SELECTION_OLD, "[plugins]\nanywhere: yes\nt1only: yes\n")
        fu.sync_plugins()
        self.assertEqual(self.installed(), ["anywhere", "t1only"])

    def test_v400_hides_and_refuses(self):
        self.write(V400_CFG, '"Flsun-V400"\n')
        self.write(fu.SELECTION_OLD, "[plugins]\nanywhere: yes\nt1only: yes\n")
        fu.sync_plugins()
        self.assertEqual(self.installed(), ["anywhere"])
        self.assertNotIn("t1only", self.read(fu.SELECTION_OLD))

    def test_v400_new_file_lists_only_its_plugins(self):
        self.write(V400_CFG, '"Flsun-V400"\n')
        fu.sync_plugins()
        text = self.read(fu.SELECTION_OLD)
        self.assertIn("\nanywhere: no\n", text)
        self.assertNotIn("t1only", text)

    def test_v400_installed_stays_listed_and_can_go(self):
        self.write(V400_CFG, '"Flsun-V400"\n')
        fu.save_state({"installed": {"t1only": {}}})
        self.write(fu.SELECTION_OLD, "[plugins]\nt1only: no\n")
        fu.sync_plugins()
        self.assertIn("\nt1only: no\n", self.read(fu.SELECTION_OLD))
        removed = [c.args[0]["name"] for c in fu.remove_plugin.call_args_list]
        self.assertEqual(removed, ["t1only"])


if __name__ == "__main__":
    unittest.main()
