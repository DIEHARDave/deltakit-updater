# The DeltaKit Updater's Moonraker component under its name from before the
# DeltaKit rename, [flsun_plugins]. Moonraker loads a component by its
# section's name; until the Updater's first run after the rename writes
# [deltakit] instead and links deltakit.py, the old link and section load
# this file, which loads deltakit.py from the same folder.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import importlib.util
import pathlib

_path = pathlib.Path(__file__).resolve().parent / "deltakit.py"
# Named as Moonraker's component, so that its relative imports
# (.update_manager) resolve.
_spec = importlib.util.spec_from_file_location(
    __name__.rsplit(".", 1)[0] + ".deltakit", _path)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
load_component = _module.load_component
