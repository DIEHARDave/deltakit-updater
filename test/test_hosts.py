#!/usr/bin/env python3
"""/etc/hosts: the hostname and localhost, each added once.

    python3 test/test_hosts.py
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_rename import fu  # noqa: E402

V400 = "127.0.0.1 github.com.cnpmjs.org\n127.0.0.1 speeder-pad\n\n"


class Hosts(unittest.TestCase):
    def fix(self, text, hostname):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "hosts")
            with open(path, "w") as f:
                f.write(text)
            with mock.patch.object(fu, "HOSTS", path), \
                    mock.patch.object(fu, "log"), \
                    mock.patch.object(fu.socket, "gethostname",
                                      return_value=hostname):
                fu.fix_hosts()
                with open(path) as f:
                    first = f.read()
                fu.fix_hosts()
                with open(path) as f:
                    self.assertEqual(f.read(), first)
            return first

    def test_v400_gets_localhost(self):
        self.assertEqual(self.fix(V400, "speeder-pad"),
                         V400 + "127.0.0.1\tlocalhost\n")

    def test_hostname(self):
        self.assertEqual(self.fix("127.0.0.1 localhost # x", "FLSunT1Pro"),
                         "127.0.0.1 localhost # x\n127.0.1.1\tFLSunT1Pro\n")

    def test_complete(self):
        text = "127.0.0.1\tlocalhost\n127.0.1.1\tpad\n"
        self.assertEqual(self.fix(text, "pad"), text)


if __name__ == "__main__":
    unittest.main()
