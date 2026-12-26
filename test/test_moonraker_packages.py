#!/usr/bin/env python3
"""DeltaKit Moonraker's keep_packages.sh, run for printers set up before it.

    python3 test/test_moonraker_packages.py
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_rename import fu  # noqa: E402


class MoonrakerPackages(unittest.TestCase):
    def test_run(self):
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.object(fu, "HOME", home), \
                mock.patch.object(fu, "log") as log, \
                mock.patch.object(fu, "run_logged", return_value=True) as run:
            repo = os.path.join(home, "deltakit-moonraker")
            fu.fix_moonraker_packages()         # not installed
            os.mkdir(repo)
            fu.fix_moonraker_packages()         # an older one, without it
            run.assert_not_called()
            script = os.path.join(repo, "keep_packages.sh")
            open(script, "w").close()
            fu.fix_moonraker_packages()
            run.assert_called_once_with(["bash", script], cwd=repo,
                                        as_user=True)
            log.assert_not_called()
            run.return_value = False
            fu.fix_moonraker_packages()
            log.assert_called_once()


if __name__ == "__main__":
    unittest.main()
