#!/usr/bin/env python3
"""The DeltaKit Updater's name before the DeltaKit rename (FLSUN_Updater).

Services installed before the rename, and Moonraker until it restarts, run
~/FLSUN_Updater/flsun_updater.py; this starts deltakit_updater.py with the
same arguments. The first run of deltakit_updater.py moves the Updater to
its DeltaKit names.
"""

import os
import sys

script = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                      "deltakit_updater.py")
os.execv(sys.executable, [sys.executable, script] + sys.argv[1:])
