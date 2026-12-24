#!/usr/bin/env python3
"""A plugin whose install failed is tried again at the next run, even though
its clone is left behind (a clone alone otherwise counts as installed: one
made by hand before the Updater is adopted).

Runs on Linux (WSL works) as any user, in a temporary home folder:

    python3 test/test_retry.py
"""

import contextlib
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_rename import fu  # noqa: E402

REPO_URL = "https://github.com/example/deltakit-foo.git"


@contextlib.contextmanager
def no_watch(p, state):
    yield


class RetryTests(unittest.TestCase):
    def plugin(self, path):
        return {"name": "deltakit-foo", "kind": "git", "abspath": path,
                "repo": REPO_URL, "title": "DeltaKit Foo"}

    def test_clone_of_a_failed_install_is_not_installed(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".git"))
            p = self.plugin(d)
            state = {"installed": {}, "failed": {}}
            with mock.patch.object(fu, "user_output", return_value=REPO_URL), \
                    mock.patch.object(fu, "is_plugin_repo", return_value=True):
                self.assertTrue(fu.is_installed(p, state))   # adopted
                state["failed"]["deltakit-foo"] = {"at": 1}
                self.assertFalse(fu.is_installed(p, state))  # retried

    def test_install_plugin_records_failure_then_success(self):
        p = self.plugin("/nonexistent")
        state = {"installed": {}, "failed": {}}
        with mock.patch.object(fu, "watch_conf", no_watch), \
                mock.patch.object(fu, "save_state"), \
                mock.patch.object(fu, "log"), \
                mock.patch.object(fu, "install_git_plugin",
                                  side_effect=[False, True]):
            fu.install_plugin(p, state, None)
            self.assertIn("deltakit-foo", state["failed"])
            self.assertNotIn("deltakit-foo", state["installed"])
            fu.install_plugin(p, state, None)
            self.assertNotIn("deltakit-foo", state["failed"])
            self.assertIn("deltakit-foo", state["installed"])

    def test_old_state_files_get_the_failed_list(self):
        with mock.patch.object(fu, "STATE", "/nonexistent/state.json"), \
                mock.patch.object(fu, "STATE_OLD", "/nonexistent/old.json"):
            self.assertEqual(fu.load_state(), {"installed": {}, "failed": {}})


if __name__ == "__main__":
    unittest.main()
