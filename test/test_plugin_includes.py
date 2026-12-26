#!/usr/bin/env python3
"""Plugins' [include] lines: ensure_plugin_includes moves them from
printer.cfg to deltakit_plugin_includes.cfg while DeltaKit Klipper runs
upstream Klipper, loses none, and puts them back once it is gone.

Runs on Linux (WSL works) as any user, in a temporary home folder:

    python3 test/test_plugin_includes.py
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_rename import HOME, Base, fu  # noqa: E402

SAVED = """\
#*# <---------------------- SAVE_CONFIG ---------------------->
#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.
#*#
#*# [probe]
#*# z_offset = 1.5
"""
STOCK = "[include timelapse.cfg]\n[include my_own.cfg]\n[mcu]\nserial: /dev/x\n\n"
PLUGIN_LINES = ["[include deltakit-updater-macros.cfg]",
                "[include flsun_macros/*.cfg]",
                "[include lanetag_klipper.cfg]",
                "[include printwarden.cfg]",
                "[include deltakit-usbnic.cfg]",
                "[include pushraker.cf[g]]"]


class PluginIncludes(Base):
    def setUp(self):
        super().setUp()
        self.dropin = os.path.join(HOME, "dropin.conf")
        p = mock.patch.object(fu, "FLSUN_KLIPPER_DROPIN", self.dropin)
        p.start()
        self.addCleanup(p.stop)
        self.before = STOCK + "\n".join(PLUGIN_LINES) + "\n\n" + SAVED
        self.write(fu.PRINTER_CFG, self.before)

    def upstream(self, script="PLUGINS = 'deltakit_plugin_includes.cfg'\n"):
        self.write(self.dropin, "")
        self.write(fu.KLIPPER_CFG_SCRIPT, script)

    def lines(self):
        return [ln for ln in self.read(fu.PLUGIN_INCLUDES).splitlines()
                if ln.startswith("[")]

    def test_moves_once(self):
        self.upstream()
        self.assertFalse(fu.ensure_plugin_includes())
        self.assertEqual(self.lines(), PLUGIN_LINES)
        stock = self.read(fu.PRINTER_CFG)
        self.assertEqual(stock, STOCK + "\n" + SAVED)
        self.assertEqual(self.read(fu.PLUGIN_INCLUDES_BACKUP), self.before)
        moved = self.read(fu.PLUGIN_INCLUDES)
        self.assertFalse(fu.ensure_plugin_includes())
        self.assertEqual(self.read(fu.PRINTER_CFG), stock)
        self.assertEqual(self.read(fu.PLUGIN_INCLUDES), moved)

    def test_stays_without_a_reader(self):
        fu.ensure_plugin_includes()                    # no DeltaKit Klipper
        self.upstream("an older version")
        fu.ensure_plugin_includes()
        os.remove(self.dropin)                         # FLSun's Klipper
        self.write(fu.KLIPPER_CFG_SCRIPT, "deltakit_plugin_includes.cfg")
        fu.ensure_plugin_includes()
        self.assertEqual(self.read(fu.PRINTER_CFG), self.before)
        self.assertFalse(os.path.exists(fu.PLUGIN_INCLUDES))

    def test_waits_for_a_print(self):
        self.upstream()
        with mock.patch.object(fu, "print_state", return_value="printing"):
            fu.ensure_plugin_includes()
        self.assertEqual(self.read(fu.PRINTER_CFG), self.before)
        self.assertFalse(os.path.exists(fu.PLUGIN_INCLUDES))

    def test_older_pushraker_keeps_its_line(self):
        self.upstream()
        # diehard-pushraker, pushraker's own plugin (~/pushraker), the old one
        for sync in fu.PUSHRAKER_SYNCS:
            with self.subTest(sync=sync):
                self.write(fu.PRINTER_CFG, self.before)
                if os.path.exists(fu.PLUGIN_INCLUDES):
                    os.remove(fu.PLUGIN_INCLUDES)
                self.write(sync, "an older version")
                fu.ensure_plugin_includes()
                self.assertEqual(self.lines(), PLUGIN_LINES[:-1])
                self.assertIn(PLUGIN_LINES[-1], self.read(fu.PRINTER_CFG))
                self.write(sync, "deltakit_plugin_includes.cfg")
                fu.ensure_plugin_includes()
                self.assertEqual(self.lines(), PLUGIN_LINES)

    def test_after_a_power_cut_and_an_older_installer(self):
        self.upstream()
        fu.ensure_plugin_includes()
        self.write(fu.PRINTER_CFG, self.before)        # the second write lost
        fu.ensure_plugin_includes()
        self.assertEqual(self.lines(), PLUGIN_LINES)
        self.assertEqual(self.read(fu.PRINTER_CFG), STOCK + "\n" + SAVED)

    def test_back_when_deltakit_klipper_is_gone(self):
        self.upstream()
        fu.ensure_plugin_includes()
        os.remove(fu.KLIPPER_CFG_SCRIPT)
        os.remove(self.dropin)
        self.assertTrue(fu.ensure_plugin_includes())
        self.assertFalse(os.path.exists(fu.PLUGIN_INCLUDES))
        text = self.read(fu.PRINTER_CFG)
        head, _, tail = text.partition(fu.SAVE_CONFIG_MARK)
        self.assertEqual([ln for ln in head.splitlines() if ln in PLUGIN_LINES],
                         PLUGIN_LINES)
        self.assertEqual(fu.SAVE_CONFIG_MARK + tail, SAVED)
        self.assertFalse(fu.ensure_plugin_includes())

    def test_macros_go_where_the_file_is(self):
        self.write(fu.PRINTER_CFG, STOCK + SAVED)
        self.upstream()
        fu.ensure_plugin_includes()
        with mock.patch.object(fu, "macros_missing", return_value=False):
            self.assertTrue(fu.ensure_macros())
            self.assertFalse(fu.ensure_macros())
        self.assertEqual(self.lines(), PLUGIN_LINES[:1])
        self.assertEqual(self.read(fu.PRINTER_CFG), STOCK + SAVED)

    def test_no_restarts_on_flsuns_klipper(self):
        self.upstream()
        fu.ensure_plugin_includes()
        os.remove(self.dropin)
        with mock.patch.object(fu, "macros_missing", return_value=True):
            fu.ensure_macros()
            self.assertFalse(fu.ensure_macros())


if __name__ == "__main__":
    unittest.main()
