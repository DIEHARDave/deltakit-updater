"""FLSUN_Updater hook for HelixScreen on the FLSun T1 Pro, T1, S1, S1 Pro
and V400.

HelixScreen replaces FLSun's stock screen app, which /etc/rc.local starts
through /home/pi/qt/out_linux/startboot.sh. The hook swaps that script,
keeps the user's config/ across updates the way HelixScreen's own installer
does, and restarts the screen. It also hands wlan0 to NetworkManager, which
HelixScreen's Wi-Fi settings use, and back to FLSun's /etc/sw on removal.

Like HelixScreen's own installer, the user's settings live in
~/printer_data/config/helixscreen/ (editable from Mainsail and Fluidd), with
links back from the install's config/. The screen runs in
helixscreen.service, listed in moonraker.asvc, so Moonraker can stop and
start it. Together that lets tools such as the HelixScreen Layout Editor
replace settings.json through Moonraker alone.

HelixScreen's releases have no T1 package, so the T1 runs the Centauri
Carbon (cc1) one: a static armv7 build for the same 480x272 panel. That
package's config/settings.json is the CC1's preset, so a fresh install gets
the flsun_t1 preset instead, with the T1's display and touch settings, which
upstream leaves out of the preset.

The S1 and S1 Pro (untested) have the same board with a 1024x600 panel and a
Goodix touch controller, and FLSun's screen app is 3d_print_gui instead of
TUI. They take the cc1 package too, from the first release whose build has
the fonts for that size. Not the ad5m package: HelixScreen then applies the
Adventurer 5M's touch calibration. They get no preset, so HelixScreen's
setup wizard runs.

The V400 (untested) has a different Linux board, FLSun's Speeder Pad
(Allwinner R818, Ubuntu 20.04 armhf), with a 1024x600 panel and a Goodix
gt9xx touch controller. Its screen is KlipperScreen, in KlipperScreen.service
(X11), not a FLSun boot script. The hook disables that unit while HelixScreen
is installed and runs HelixScreen in its own helixscreen.service
(helixscreen_v400.service), which conflicts with it; on removal KlipperScreen
is enabled again. NetworkManager already manages Wi-Fi there, so Wi-Fi isn't
switched. It takes the cc1 package from the same release as the S1, and the
setup wizard runs.

Two V400-only panel fixes go with it: a one-time device-tree patch that frees
pin PD23 for the backlight (hooks/v400_dtb.py, applied by _patch_v400_dtb),
and InaccessiblePaths=/dev/disp in helixscreen_v400.service so HelixScreen
never disables the LCD through the Allwinner disp device. Both are explained
where they live.
"""

import json
import os
import re
import shutil
import signal
import struct
import subprocess
import time

HOOKS_DIR = os.path.dirname(os.path.realpath(__file__))
BOOT_SCRIPT = os.path.join(HOOKS_DIR, "helixscreen_startboot.sh")
WIFI_SCRIPT_SRC = os.path.join(HOOKS_DIR, "helixscreen_wifi.sh")
STOCK_SCRIPTS = {"t1": os.path.join(HOOKS_DIR, "flsun_startboot.sh"),
                 "s1": os.path.join(HOOKS_DIR, "flsun_s1_startboot.sh")}
STOCK_APPS = {"t1": "TUI", "s1": "3d_print_gui"}
QT_DIR = "/home/pi/qt/out_linux"
STARTBOOT = os.path.join(QT_DIR, "startboot.sh")
PRODUCT_INI = os.path.join(QT_DIR, "product.ini")
WIFI_SCRIPT = os.path.join(QT_DIR, "helixscreen_wifi.sh")
STARTBOOT_FLSUN = STARTBOOT + ".flsun"
STATE_DIR = "/home/pi/helixscreen-state"
CONFIG_BACKUP = "/home/pi/helixscreen-config.bak"
SCREEN_UNIT = "flsun-screen"
HELIX_UNIT = "helixscreen"
UNIT_SRC = os.path.join(HOOKS_DIR, "helixscreen.service")
V400_UNIT_SRC = os.path.join(HOOKS_DIR, "helixscreen_v400.service")
# The V400's screen, which HelixScreen replaces there.
KS_UNIT = "KlipperScreen.service"
# The kernel consoles. helixscreen_v400.service unbinds the framebuffer one
# (fbcon) so tty1 doesn't paint over HelixScreen; removal binds it again.
VTCONSOLE_DIR = "/sys/class/vtconsole"
# FLSun's printer name in the V400's older folder layout, or through
# DeltaKit's ~/printer_data/config link to it.
PRINTERNAME_CFGS = ["/home/pi/printer_data/config/printername.cfg",
                    "/home/pi/klipper_config/printer_1/printername.cfg"]
UNIT_FILE = "/etc/systemd/system/helixscreen.service"
HOLD_UNIT = "flsun-screen-hold"
HOLD_UNIT_SRC = os.path.join(HOOKS_DIR, HOLD_UNIT + ".service")
HOLD_UNIT_FILE = "/etc/systemd/system/%s.service" % HOLD_UNIT
ASVC = "/home/pi/printer_data/moonraker.asvc"
PD_CONFIG = "/home/pi/printer_data/config"
PD_HELIX = os.path.join(PD_CONFIG, "helixscreen")
REMOTE_SCREEN_DIR = "/home/pi/deltakit-remotescreen"
SHARE_MARKER = os.path.join(PD_HELIX, ".flsun_screen_sharing")
RS_UNIT = "flsun_remote_screen"
RS_UNIT_SRC = os.path.join(REMOTE_SCREEN_DIR, "system", RS_UNIT + ".service")
RS_UNIT_FILE = "/etc/systemd/system/%s.service" % RS_UNIT

# From HelixScreen's installer (scripts/lib/installer/platform.sh,
# HELIX_USER_CONFIG_FILES / _DIRS): the user's files, kept in printer_data.
USER_FILES = [
    "settings.json", "helixscreen.env", ".disabled_services", "tool_spools.json",
    "pending_remap.json", "crash_history.json", "user_filaments.json",
    ".webcams_backup.json", ".camera_migrated", ".klipper_includes",
    ".k2cam_webcam_disabled", ".seeded_settings", ".platform_hook",
    ".nginx_webcam_accesslog", ".nginx_remote_screen", ".remote_screen_route",
    ".install_source",
]
USER_DIRS = ["custom_images", "themes", "printer_database.d"]

# From HelixScreen's installer (scripts/lib/installer/release.sh): anything
# else in the old config/ that the new release doesn't ship is carried over.
NEVER_KEEP = {
    "crash.txt", "crash_report.txt", ".crash_restart_count",
    ".helix-fresh-install", "printer_database.json", "printing_tips.json",
    "default_layout.json", "helix_macros.cfg", "presets",
    "print_start_profiles", "sounds", "platform",
}

# The tlsc6x digitizer is mounted portrait (272x480) but declares the
# display's 480x272 range, and lv_evdev clamps to the declared range before
# any calibration matrix runs. A swapped, inverted stored range maps it.
T1_DISPLAY = {"rotate": 0, "rotation_probed": True}
T1_INPUT = {
    "touch_device": "/dev/input/event1",
    "calibration": {"a": 1.0, "b": 0.0, "c": 0.0, "d": 0.0, "e": 1.0,
                    "f": 0.0, "valid": False},
    "touch_range": {"valid": True, "swap_axes": True, "min_x": -19,
                    "max_x": 486, "min_y": 267, "max_y": -3, "rotation": 0},
}
# The S1's panel is landscape, so no rotation. Touch is left to HelixScreen:
# the Goodix driver's range is the panel's with the axes swapped (600x1024),
# which HelixScreen recognizes.
S1_DISPLAY = {"rotate": 0, "rotation_probed": True}
# The first cc1 build with fonts for more than 480x272.
S1_MIN_RELEASE = "v1.2.0-alpha.6"
# The V400's 1024x600 panel is landscape too. Its Goodix touch declares
# 800x480 (ctp_screen_max_x/y in the Speeder Pad's device tree) with no
# swapped or inverted axes; left to HelixScreen and its wizard.
V400_DISPLAY = {"rotate": 0, "rotation_probed": True}
# Models that take the cc1 package only from S1_MIN_RELEASE on.
LARGE_SCREEN = ("s1", "v400")
# HelixScreen runs as root here and takes these boards for a Centauri Carbon
# (see PACKAGE), so it makes /user-resource/helixscreen-state, the CC1's
# state root on its data partition, at the top of the filesystem. The cache
# goes to /var/cache/helixscreen instead (HELIX_CACHE_DIR in the units).
# The state root has no override, so it becomes a link to /var/lib/helixscreen,
# HelixScreen's state folder on a Raspberry Pi, and only that link is left
# under /user-resource.
CC1_ROOT_PARENT = "/user-resource"
CC1_STATE_ROOT = "/user-resource/helixscreen-state"
STATE_HOME = "/var/lib/helixscreen"
CACHE_HOME = "/var/cache/helixscreen"
# The package every model here runs. HelixScreen's in-app updater fetches
# the asset release_info.json names: the cc1 build can't tell these boards
# from the hardware (no Centauri Carbon or AD5M markers), so that file is
# what keeps its updates on cc1. HelixScreen's own installer, run by hand,
# takes the T1s, S1s and the V400 for a 32-bit Pi and installs pi32 instead.
PACKAGE = "helixscreen-cc1.zip"
ENV_UPDATES = "HELIX_DISABLE_AUTO_UPDATES"


def _model():
    """"v400", "s1" for the S1 and S1 Pro, else "t1". The V400 names itself
    in printername.cfg ("Flsun-V400"); FLSun's product.ini names the S1s;
    the T1s have neither."""
    for path in PRINTERNAME_CFGS:
        try:
            with open(path, errors="replace") as f:
                if re.search(r"v400", f.read(), re.I):
                    return "v400"
        except OSError:
            pass
    try:
        with open(PRODUCT_INI, errors="replace") as f:
            m = re.search(r"^\s*ProductType\s*=\s*(\S+)", f.read(), re.M)
    except OSError:
        m = None
    if m:
        return "s1" if m.group(1).lower().startswith("s1") else "t1"
    if (os.path.exists(os.path.join(QT_DIR, STOCK_APPS["s1"]))
            and not os.path.exists(os.path.join(QT_DIR, STOCK_APPS["t1"]))):
        return "s1"
    return "t1"


def _version_key(tag):
    """Sorts v1.2.0-alpha.6 < v1.2.0-beta.1 < v1.2.0. None if unreadable."""
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)(?:-([a-z]+)\.?(\d*))?$", tag)
    if not m:
        return None
    return (tuple(int(n) for n in m.group(1, 2, 3)),
            m.group(4) or "~", int(m.group(5) or 0))


def accepts_release(spec, tag, log):
    """Whether a new install can start from this release."""
    model = _model()
    if model not in LARGE_SCREEN:
        return True
    key = _version_key(tag)
    if key is not None and key >= _version_key(S1_MIN_RELEASE):
        return True
    log("  skipping HelixScreen %s: no fonts for the %s's screen"
        % (tag, model.upper()))
    return False


def _copy(src, dst):
    if os.path.isdir(src) and not os.path.islink(src):
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst, follow_symlinks=False)


def _keep_config(old_cfg, new_cfg):
    for name in os.listdir(old_cfg):
        if name in NEVER_KEEP or re.match(r"crash_.*\.txt$", name):
            continue
        src, dst = os.path.join(old_cfg, name), os.path.join(new_cfg, name)
        if not os.path.lexists(dst):
            _copy(src, dst)
        elif os.path.isdir(src) and os.path.isdir(dst):
            for sub in os.listdir(src):
                if name == "themes" and sub == "defaults":
                    continue
                if not os.path.lexists(os.path.join(dst, sub)):
                    _copy(os.path.join(src, sub), os.path.join(dst, sub))


def _screen_settings(new_root, log):
    """Replaces the CC1 package's settings.json with the printer's. Settings kept
    from an earlier install are left alone."""
    path = os.path.join(new_root, "config", "settings.json")
    try:
        with open(path) as f:
            settings = json.load(f)
    except (OSError, ValueError):
        settings = None
    if settings is not None and settings.get("preset") != "cc1":
        return
    model = _model()
    if model == "s1":
        settings = {"wizard_completed": False, "display": dict(S1_DISPLAY)}
        log("Setting up HelixScreen for the S1's screen (untested)")
    elif model == "v400":
        settings = {"wizard_completed": False, "display": dict(V400_DISPLAY)}
        log("Setting up HelixScreen for the V400's screen (untested)")
    else:
        preset = os.path.join(new_root, "assets", "config", "presets",
                              "flsun_t1.json")
        try:
            with open(preset) as f:
                settings = json.load(f)
        except (OSError, ValueError) as e:
            log("WARNING: can't read %s (%s); detection will pick the preset"
                % (preset, e))
            settings = {"wizard_completed": False}
        settings.setdefault("display", {}).update(T1_DISPLAY)
        settings.setdefault("input", {}).update(T1_INPUT)
        log("Setting up HelixScreen for the T1 Pro's screen")
    path = os.path.realpath(path)  # write through a link into printer_data
    with open(path + ".tmp", "w") as f:
        json.dump(settings, f, indent=2)
    os.replace(path + ".tmp", path)


def _allow_self_update(install_dir, log):
    """HelixScreen updates itself on the T1 Pro (tested 1.1.2 to
    1.2.0-alpha.6): its installer takes the T1 for a 32-bit Pi (pi32) and
    keeps our service and boot script. Takes out the line earlier versions
    of this hook added. Returns True if the file changed."""
    path = os.path.realpath(os.path.join(install_dir, "config", "helixscreen.env"))
    try:
        with open(path) as f:
            env = f.read()
    except FileNotFoundError:
        return False
    new = re.sub(r"\n?# Set by FLSUN_Updater: HelixScreen's own updater can't"
                 r" install on the T1 Pro\.\n", "\n", env)
    new = re.sub(r"^\s*%s=.*\n?" % ENV_UPDATES, "", new, flags=re.M)
    if new == env:
        return False
    log("Turning HelixScreen's own updater back on")
    with open(path, "w") as f:  # in place: the launcher checks its owner
        f.write(new)
    return True


def _own_pd():
    """printer_data belongs to pi (Moonraker). apply_release's chown -R of a
    root-owned install follows the config/ links, so set it back. FLSun
    ships printer_data/config as 777; HelixScreen's launcher (root) skips
    helixscreen.env when its folder is group- or world-writable, so those
    write bits come off here."""
    if not os.path.isdir(PD_HELIX):
        return
    st = os.stat(PD_CONFIG)
    for dirpath, dirnames, filenames in os.walk(PD_HELIX):
        for name in [dirpath] + [os.path.join(dirpath, n) for n in dirnames + filenames]:
            try:
                os.lchown(name, st.st_uid, st.st_gid)
                if not os.path.islink(name):
                    mode = os.stat(name).st_mode & 0o7777
                    if mode & 0o022:
                        os.chmod(name, mode & ~0o022)
            except OSError:
                pass


def _link_state(install_dir):
    """(config dir, names that aren't linked into printer_data yet)."""
    cfg = os.path.join(install_dir, "config")
    if not os.path.isdir(cfg) or not os.path.isdir(PD_CONFIG):
        return cfg, []
    todo = []
    for name in USER_FILES + USER_DIRS:
        inst, pd = os.path.join(cfg, name), os.path.join(PD_HELIX, name)
        if os.path.islink(inst):
            if os.path.realpath(inst) != os.path.realpath(pd) or not os.path.lexists(pd):
                todo.append(name)
        elif os.path.lexists(inst) or os.path.lexists(pd):
            todo.append(name)
    return cfg, todo


def _link_user_config(install_dir, log):
    """Moves the user's files into printer_data and links them back, as
    HelixScreen's installer does. A copy already in printer_data wins.
    Returns True if anything changed."""
    cfg, todo = _link_state(install_dir)
    if not todo:
        return False
    os.makedirs(PD_HELIX, exist_ok=True)
    for name in todo:
        inst, pd = os.path.join(cfg, name), os.path.join(PD_HELIX, name)
        if os.path.islink(inst):
            os.remove(inst)
        elif os.path.isdir(inst):
            if not os.path.lexists(pd):
                shutil.move(inst, pd)
            else:
                for sub in os.listdir(inst):
                    if not os.path.lexists(os.path.join(pd, sub)):
                        shutil.move(os.path.join(inst, sub), os.path.join(pd, sub))
                shutil.rmtree(inst)
        elif os.path.lexists(inst):
            if not os.path.lexists(pd):
                shutil.move(inst, pd)
            else:
                os.remove(inst)
        if os.path.lexists(pd):
            os.symlink(pd, inst)
    _own_pd()
    log("HelixScreen's settings are in %s (editable from Mainsail/Fluidd)"
        % PD_HELIX)
    return True


def _share_state():
    """(settings path, settings, printer entry) when HelixScreen's screen
    sharing should be turned on for FLSUN_RemoteScreen, else None.

    FLSUN_RemoteScreen stands down while HelixScreen serves the screen
    itself, so with both installed the sharing is turned on once. The marker
    keeps a later choice made on the screen (sharing off) from being undone;
    FLSUN_RemoteScreen then serves the screen again."""
    if not os.path.isdir(REMOTE_SCREEN_DIR) or os.path.exists(SHARE_MARKER):
        return None
    path = os.path.realpath(os.path.join(PD_HELIX, "settings.json"))
    try:
        with open(path) as f:
            settings = json.load(f)
    except (OSError, ValueError):
        return None
    printers = settings.get("printers")
    if not isinstance(printers, dict):
        return None  # not set up yet; HelixScreen's first run makes it
    printer = printers.get(settings.get("active_printer_id") or "default")
    if not isinstance(printer, dict):
        return None
    share = printer.get("remote_screen")
    if isinstance(share, dict) and share.get("enabled") and share.get("control"):
        _mark_shared()  # already on: nothing to change, no restart
        return None
    return path, settings, printer


def _mark_shared():
    with open(SHARE_MARKER, "w") as f:
        f.write("HelixScreen screen sharing was turned on for"
                " FLSUN_RemoteScreen. Delete this file to have FLSUN_Updater"
                " turn it on again.\n")


def _share_screen(log):
    """Turns on HelixScreen's screen sharing, with control. Call with the
    screen stopped, so HelixScreen doesn't save over it."""
    state = _share_state()
    if state is None:
        return
    path, settings, printer = state
    share = printer.get("remote_screen")
    if not isinstance(share, dict):
        share = printer["remote_screen"] = {}
    log("Turning on HelixScreen's screen sharing; DeltaKit Remote Screen"
        " hands /screen/ over to it")
    share["enabled"] = share["control"] = True
    shutil.copy2(path, path + ".pre-screen-sharing")
    with open(path + ".tmp", "w") as f:
        json.dump(settings, f, indent=2)
    os.replace(path + ".tmp", path)
    _mark_shared()


def _v400_enable_remote_screen(log):
    """Turn on HelixScreen's own screen sharing (remote view and control), so
    the V400's screen is reachable at http://<printer-ip>:7130. Unlike
    _share_screen, this does not depend on FLSUN_RemoteScreen (the V400 has
    none - its stock screen is KlipperScreen, not FLSun's Qt app). The marker
    makes it one-time, so a later 'off' chosen on the screen is not undone.
    Call with the screen stopped so HelixScreen doesn't save over it."""
    if os.path.exists(SHARE_MARKER):
        return
    path = os.path.realpath(os.path.join(PD_HELIX, "settings.json"))
    try:
        with open(path) as f:
            settings = json.load(f)
    except (OSError, ValueError):
        return  # not set up yet; HelixScreen's first run makes it
    printers = settings.get("printers")
    if not isinstance(printers, dict):
        return
    printer = printers.get(settings.get("active_printer_id") or "default")
    if not isinstance(printer, dict):
        return
    share = printer.get("remote_screen")
    if isinstance(share, dict) and share.get("enabled") and share.get("control"):
        _mark_shared()  # already on
        return
    log("Turning on HelixScreen's screen sharing; the screen is at "
        "http://<printer-ip>:7130")
    printer["remote_screen"] = {"enabled": True, "control": True}
    shutil.copy2(path, path + ".pre-screen-sharing")
    with open(path + ".tmp", "w") as f:
        json.dump(settings, f, indent=2)
    os.replace(path + ".tmp", path)
    _mark_shared()


def _remote_screen_unit():
    """Copies FLSUN_RemoteScreen's service unit into place if it changed:
    older installs lack the exit status that keeps it stopped."""
    if not os.path.isfile(RS_UNIT_SRC):
        return False
    try:
        with open(RS_UNIT_SRC, "rb") as f:
            new = f.read()
        with open(RS_UNIT_FILE, "rb") as f:
            same = f.read() == new
    except OSError:
        same = False
    if not same:
        shutil.copyfile(RS_UNIT_SRC, RS_UNIT_FILE)
        os.chmod(RS_UNIT_FILE, 0o644)
        subprocess.call(["systemctl", "daemon-reload"])
    return True


def _remote_screen(helix, log):
    """FLSUN_RemoteScreen is for FLSun's stock screen only: HelixScreen
    shares the screen itself. With HelixScreen installed its service is
    turned off; it starts once, takes its Screen webcam out of the
    dashboard and exits for good. Without, it is turned back on."""
    if not _remote_screen_unit():
        return
    unit = RS_UNIT + ".service"
    enabled = subprocess.call(["systemctl", "is-enabled", "--quiet", unit],
                              stderr=subprocess.DEVNULL) == 0
    if helix and enabled:
        log("Turning off DeltaKit Remote Screen: HelixScreen shares the screen")
        subprocess.call(["systemctl", "disable", unit],
                        stderr=subprocess.DEVNULL)
        # A release from before this exits only once it knows HelixScreen.
        try:
            with open(os.path.join(REMOTE_SCREEN_DIR, "server",
                                   "remote_screen.py")) as f:
                knows = "EXIT_HELIXSCREEN" in f.read()
        except OSError:
            knows = False
        subprocess.call(["systemctl", "restart" if knows else "stop", unit])
    elif not helix and not enabled:
        log("Turning DeltaKit Remote Screen back on for FLSun's screen")
        subprocess.call(["systemctl", "enable", unit],
                        stderr=subprocess.DEVNULL)
        subprocess.call(["systemctl", "restart", unit])


def post_extract(spec, old_root, new_root, log):
    """Called with the new release unpacked beside the old install (if
    any), after persistent_files were copied over."""
    old_cfg = os.path.join(old_root, "config")
    new_cfg = os.path.join(new_root, "config")
    if not os.path.isdir(new_cfg):
        return
    if os.path.isdir(old_cfg):
        _keep_config(old_cfg, new_cfg)
    _screen_settings(new_root, log)
    _allow_self_update(new_root, log)
    _link_user_config(new_root, log)


# ------------------------------------------------- service for Moonraker

def _install_unit(log):
    """Installs helixscreen.service and lists it in moonraker.asvc.
    Returns True if the unit changed."""
    with open(V400_UNIT_SRC if _model() == "v400" else UNIT_SRC) as f:
        unit = f.read()
    try:
        with open(UNIT_FILE) as f:
            changed = f.read() != unit
    except FileNotFoundError:
        changed = True
    if changed:
        with open(UNIT_FILE + ".tmp", "w") as f:
            f.write(unit)
        os.chmod(UNIT_FILE + ".tmp", 0o644)
        os.replace(UNIT_FILE + ".tmp", UNIT_FILE)
        subprocess.call(["systemctl", "daemon-reload"])
        log("Installed helixscreen.service")
    # Enabled so it is loaded at boot; Moonraker lists only loaded units.
    if subprocess.call(["systemctl", "is-enabled", "--quiet", HELIX_UNIT + ".service"]) != 0:
        subprocess.call(["systemctl", "enable", HELIX_UNIT + ".service"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        changed = True
    _set_asvc(True, log)
    return changed


def _hold_monitor(log):
    """Keeps FLSun's monitor.service, where it runs, from starting the stock
    screen over HelixScreen. Call before stopping the stock screen."""
    if subprocess.call(["systemctl", "is-enabled", "--quiet", "monitor.service"],
                       stderr=subprocess.DEVNULL) != 0:
        return
    with open(HOLD_UNIT_SRC) as f:
        unit = f.read()
    try:
        with open(HOLD_UNIT_FILE) as f:
            same = f.read() == unit
    except FileNotFoundError:
        same = False
    if not same:
        with open(HOLD_UNIT_FILE + ".tmp", "w") as f:
            f.write(unit)
        os.chmod(HOLD_UNIT_FILE + ".tmp", 0o644)
        os.replace(HOLD_UNIT_FILE + ".tmp", HOLD_UNIT_FILE)
        subprocess.call(["systemctl", "daemon-reload"])
        log("Installed %s.service: keeps FLSun's monitor from restarting the"
            " stock screen" % HOLD_UNIT)
    subprocess.call(["systemctl", "enable", "--now", HOLD_UNIT + ".service"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _release_monitor():
    if os.path.exists(HOLD_UNIT_FILE):
        subprocess.call(["systemctl", "disable", "--now", HOLD_UNIT + ".service"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.remove(HOLD_UNIT_FILE)
        subprocess.call(["systemctl", "daemon-reload"])


def _set_asvc(present, log):
    """Adds or removes helixscreen in moonraker.asvc. Moonraker reads the
    list at startup, so it is restarted shortly after a change."""
    try:
        with open(ASVC) as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        if not present:
            return
        lines = []
    has = HELIX_UNIT in (l.strip() for l in lines)
    if has == present:
        return
    if present:
        lines.append(HELIX_UNIT)
    else:
        lines = [l for l in lines if l.strip() != HELIX_UNIT]
    with open(ASVC + ".tmp", "w") as f:
        f.write("\n".join(lines) + "\n")
    if os.path.exists(ASVC):
        st = os.stat(ASVC)
        os.chown(ASVC + ".tmp", st.st_uid, st.st_gid)
        os.chmod(ASVC + ".tmp", st.st_mode & 0o777)
    os.replace(ASVC + ".tmp", ASVC)
    log("%s helixscreen %s moonraker.asvc; restarting Moonraker shortly"
        % ("Added" if present else "Removed", "to" if present else "from"))
    # Delayed, so a Moonraker-started update isn't cut off mid-run.
    subprocess.call(["systemd-run", "--on-active=15", "--unit=flsun-asvc-moonraker-restart",
                     "systemctl", "try-restart", "moonraker.service"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _remove_unit(log):
    _set_asvc(False, log)
    if os.path.exists(UNIT_FILE):
        subprocess.call(["systemctl", "disable", HELIX_UNIT + ".service"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.remove(UNIT_FILE)
        subprocess.call(["systemctl", "daemon-reload"])
        log("Removed helixscreen.service")


# ------------------------------------------------------------------ screen

def _screen_pids(install_dir):
    helix_bin = install_dir + "/bin/"
    stock = [os.path.join(QT_DIR, app) for app in STOCK_APPS.values()]
    pids = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        try:
            with open("/proc/%s/cmdline" % pid, "rb") as f:
                args = [a.decode(errors="replace")
                        for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        if not args:
            continue
        prog = args[1] if (os.path.basename(args[0]) == "sh"
                           and len(args) > 1) else args[0]
        if prog.startswith(helix_bin) or prog in stock:
            pids.append(int(pid))
    return pids


def _stop_screen(install_dir):
    for unit in (HELIX_UNIT, SCREEN_UNIT):
        for cmd in ("stop", "reset-failed"):
            subprocess.call(["systemctl", cmd, unit + ".service"],
                            stderr=subprocess.DEVNULL)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        pids = _screen_pids(install_dir)
        if not pids:
            return
        for pid in pids:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        time.sleep(3)


def _start_screen(log):
    log("Starting the screen")
    if _model() == "v400":
        # helixscreen.service conflicts with KlipperScreen.service, so
        # starting either one stops the other.
        unit = HELIX_UNIT + ".service" if os.path.exists(UNIT_FILE) else KS_UNIT
        subprocess.call(["systemctl", "start", unit])
        return
    if _is_helix_script(STARTBOOT) and os.path.exists(UNIT_FILE):
        subprocess.call(["systemctl", "start", HELIX_UNIT + ".service"])
        return
    # Starts the screen as rc.local does at boot, after sourcing /etc/profile:
    # the stock screen needs its Qt library paths. RemainAfterExit keeps the
    # stock app, which its start script backgrounds, from being killed.
    subprocess.call([
        "systemd-run", "--unit=" + SCREEN_UNIT, "-p", "RemainAfterExit=yes",
        "--description=Touchscreen (restarted by FLSUN_Updater)",
        "/bin/sh", "-c", '. /etc/profile; exec "$0"', STARTBOOT],
        stdout=subprocess.DEVNULL)


def _restart_screen(spec, log):
    _stop_screen(spec["abspath"])
    _start_screen(log)


def _is_helix_script(path):
    try:
        with open(path, "rb") as f:
            return b"helix-launcher" in f.read()
    except OSError:
        return False


def _is_stock_script(path):
    """True if path is a non-empty script that starts FLSun's screen app."""
    # Binary: FLSun's script has Chinese comments, and the service may run
    # with an ASCII locale.
    try:
        with open(path, "rb") as f:
            app = "out_linux/" + STOCK_APPS[_model()]
            return app.encode() in f.read()
    except OSError:
        return False


def _repair_stock_script(log):
    """Some printers' startboot.sh was already empty before HelixScreen
    went on, which left an empty startboot.sh.flsun and a screen stuck on
    the boot logo. Puts back FLSun's stock script (hooks/flsun_startboot.sh,
    copied from a T1 Pro, or flsun_s1_startboot.sh from FLSun's S1 firmware)
    when the kept one is missing or broken."""
    if _is_stock_script(STARTBOOT_FLSUN):
        return
    log("%s is missing or broken; putting back FLSun's stock script"
        % STARTBOOT_FLSUN)
    if os.path.exists(STARTBOOT_FLSUN):
        shutil.copy2(STARTBOOT_FLSUN, STARTBOOT_FLSUN + ".broken")
    tmp = STARTBOOT_FLSUN + ".tmp"
    shutil.copyfile(STOCK_SCRIPTS[_model()], tmp)
    os.chmod(tmp, 0o755)
    os.replace(tmp, STARTBOOT_FLSUN)


def _write_script(src, dst):
    """Returns True if dst changed."""
    with open(src) as f:
        script = f.read()
    try:
        with open(dst) as f:
            if f.read() == script:
                return False
    except FileNotFoundError:
        pass
    tmp = dst + ".tmp"
    with open(tmp, "w") as f:
        f.write(script)
    os.chmod(tmp, 0o755)
    os.replace(tmp, dst)
    return True


def _install_boot_script(log):
    """Returns True if the boot scripts changed. FLSun firmware updates can
    put the stock script back."""
    if not os.path.isdir(QT_DIR):
        log("WARNING: %s not found; HelixScreen won't start at boot" % QT_DIR)
        return False
    # The boot script runs the Wi-Fi script, so install that first.
    changed = _write_script(WIFI_SCRIPT_SRC, WIFI_SCRIPT)
    if os.path.exists(STARTBOOT) and not _is_helix_script(STARTBOOT):
        if _is_stock_script(STARTBOOT):
            log("Keeping FLSun's screen start script as " + STARTBOOT_FLSUN)
            shutil.copy2(STARTBOOT, STARTBOOT_FLSUN)
        else:
            log("WARNING: %s is empty or doesn't start FLSun's screen; "
                "not keeping it" % STARTBOOT)
    _repair_stock_script(log)
    if _write_script(BOOT_SCRIPT, STARTBOOT):
        log("Setting the screen to start HelixScreen at boot")
        changed = True
    return changed


def _state_moved():
    return (os.path.islink(CC1_STATE_ROOT)
            and os.readlink(CC1_STATE_ROOT) == STATE_HOME)


def _move_state(log):
    """Points HelixScreen's CC1 state root at STATE_HOME, carrying over what
    an earlier run left there (telemetry_device.json keeps the device id);
    its cache is dropped, as it is only a cache. Call with the screen
    stopped. Returns True if anything changed."""
    if _state_moved():
        return False
    os.makedirs(STATE_HOME, exist_ok=True)
    if os.path.lexists(CC1_STATE_ROOT):
        if os.path.isdir(CC1_STATE_ROOT) and not os.path.islink(CC1_STATE_ROOT):
            for name in os.listdir(CC1_STATE_ROOT):
                dst = os.path.join(STATE_HOME, name)
                if name == "cache" or os.path.lexists(dst):
                    continue
                shutil.move(os.path.join(CC1_STATE_ROOT, name), dst)
            shutil.rmtree(CC1_STATE_ROOT)
        else:
            os.remove(CC1_STATE_ROOT)
    os.makedirs(CC1_ROOT_PARENT, exist_ok=True)
    os.symlink(STATE_HOME, CC1_STATE_ROOT)
    log("Moved HelixScreen's state from %s to %s (a link stays), and its "
        "cache to %s" % (CC1_STATE_ROOT, STATE_HOME, CACHE_HOME))
    return True


def _unmove_state(log):
    """On removal: takes the link away, and /user-resource with it when
    nothing else is in it. STATE_HOME stays, with HelixScreen's own backups;
    the cache goes."""
    if os.path.islink(CC1_STATE_ROOT):
        os.remove(CC1_STATE_ROOT)
        try:
            os.rmdir(CC1_ROOT_PARENT)
        except OSError:
            pass
        log("Removed the %s link" % CC1_STATE_ROOT)
    shutil.rmtree(CACHE_HOME, ignore_errors=True)


def _static_arm32(path):
    """True for a 32-bit ARM ELF without an interpreter: the cc1 build. The
    pi32 build is dynamic (/lib/ld-linux-armhf.so.3)."""
    try:
        with open(path, "rb") as f:
            head = f.read(52)
            if len(head) < 52 or head[:4] != b"\x7fELF" or head[4] != 1 \
                    or head[5] != 1 or head[18] != 0x28:
                return False
            phoff, = struct.unpack_from("<I", head, 28)
            phentsize, phnum = struct.unpack_from("<HH", head, 42)
            for i in range(phnum):
                f.seek(phoff + i * phentsize)
                if struct.unpack("<I", f.read(4))[0] == 3:  # PT_INTERP
                    return False
            return True
    except (OSError, struct.error):
        return False


def _check_package(install_dir, log):
    """Keeps HelixScreen's in-app updates on the cc1 package. Puts back
    asset_name in release_info.json when it went missing (the app would then
    find no update for this board), and warns when another package, such as
    pi32 from HelixScreen's own installer, has taken the install's place."""
    path = os.path.join(install_dir, "release_info.json")
    try:
        with open(path) as f:
            info = json.load(f)
    except FileNotFoundError:
        info = None
    except (OSError, ValueError):
        info = None
    if not isinstance(info, dict):
        info = None
    asset = (info or {}).get("asset_name") or ""
    if asset == PACKAGE:
        return
    if asset:
        log("WARNING: HelixScreen's %s package is installed in place of %s "
            "(HelixScreen's own installer picks it on this printer). It hasn't "
            "been tried here; to go back, turn helixscreen off and on again in "
            "the PLUGINS window (settings are kept)" % (asset, PACKAGE))
        return
    if not _static_arm32(os.path.join(install_dir, "bin", "helix-screen")):
        return
    info = dict(info or {"project_name": "helixscreen",
                         "project_owner": "prestonbrown"})
    info["asset_name"] = PACKAGE
    with open(path + ".tmp", "w") as f:
        json.dump(info, f)
    os.replace(path + ".tmp", path)
    log("Put back asset_name %s in %s, so HelixScreen keeps updating"
        " from the cc1 package" % (PACKAGE, path))


# ------------------------------------------------------------------- V400

def _unit_enabled(unit):
    return subprocess.call(["systemctl", "is-enabled", "--quiet", unit],
                           stderr=subprocess.DEVNULL) == 0


def _klipperscreen(on, log):
    """Turns the V400's KlipperScreen.service on (enabled and started) or
    off (disabled and stopped). Returns True if it was changed."""
    if not os.path.exists("/etc/systemd/system/" + KS_UNIT) \
            and not os.path.exists("/lib/systemd/system/" + KS_UNIT):
        return False
    if on == _unit_enabled(KS_UNIT):
        return False
    log("%s KlipperScreen" % ("Turning back on" if on else "Turning off"))
    subprocess.call(["systemctl", "enable" if on else "disable", "--now",
                     KS_UNIT], stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL)
    return True


def _keep_settings(spec, log):
    cfg = os.path.join(spec["abspath"], "config")
    if os.path.isdir(cfg):
        shutil.rmtree(CONFIG_BACKUP, ignore_errors=True)
        # symlinks=False: copy what the links into printer_data point to.
        shutil.copytree(cfg, CONFIG_BACKUP, symlinks=False,
                        ignore_dangling_symlinks=True)
        log("HelixScreen's settings are kept in " + CONFIG_BACKUP)
        if os.path.isdir(PD_HELIX):
            log("They also stay in " + PD_HELIX + "; a reinstall picks them up")
    shutil.rmtree(STATE_DIR, ignore_errors=True)


def _patch_v400_dtb(log):
    """Remove pin PD23 from the lcd0 RGB24 pinctrl groups in the stored device
    tree, so the LCD panel survives the pinctrl re-applies that a blank/unblank
    or mode set triggers (see hooks/v400_dtb.py for the full story). One-time,
    idempotent, and self-skipping; takes effect on the next reboot. A failure
    leaves the DTB untouched (the module checks before it writes), so the worst
    case is HelixScreen staying dark, not a pad that won't boot."""
    try:
        import importlib.util
        path = os.path.join(HOOKS_DIR, "v400_dtb.py")
        spec = importlib.util.spec_from_file_location("v400_dtb", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        disk = mod.emmc_disk()
        if not disk:
            log("V400 DTB patch: could not find the boot disk, skipping")
            return
        if mod.needs_patch(disk):
            mod.patch(disk, log)
    except Exception as e:
        log("V400 DTB patch skipped: %s" % e)


V400_SYSCTL_FILE = "/etc/sysctl.d/99-deltakit-disable-ipv6.conf"
V400_SYSCTL_BODY = (
    "# DeltaKit: the V400 image has no IPv6 default route, but DNS returns\n"
    "# AAAA records; the statically-linked helix-screen tries IPv6 first and\n"
    "# cannot fall back to IPv4, so its update, catalog and telemetry fetches\n"
    "# fail (and so does uploading a debug bundle). Disable IPv6 so name\n"
    "# resolution hands the screen reachable IPv4 addresses.\n"
    "net.ipv6.conf.all.disable_ipv6=1\n"
    "net.ipv6.conf.default.disable_ipv6=1\n"
)


def _v400_prefer_ipv4(log):
    """Disable IPv6 on the V400 so the statically-linked helix-screen can reach
    the internet. The image enables IPv6 and DNS returns AAAA records, but the
    pad has no IPv6 default route; helix-screen connects to the IPv6 address it
    resolved and never falls back to IPv4, so every direct HTTPS fetch (its
    update check, HelixScreen's own plugin catalog, telemetry, debug-bundle
    upload) fails. Idempotent: writes the sysctl drop-in once, then applies it
    live by writing /proc/sys directly (no dependency on the sysctl binary)."""
    try:
        current = ""
        if os.path.exists(V400_SYSCTL_FILE):
            with open(V400_SYSCTL_FILE) as f:
                current = f.read()
        if current != V400_SYSCTL_BODY:
            with open(V400_SYSCTL_FILE + ".tmp", "w") as f:
                f.write(V400_SYSCTL_BODY)
            os.chmod(V400_SYSCTL_FILE + ".tmp", 0o644)
            os.replace(V400_SYSCTL_FILE + ".tmp", V400_SYSCTL_FILE)
            log("V400: disabled IPv6 so the screen can reach the internet (%s)"
                % V400_SYSCTL_FILE)
        for key in ("all", "default"):
            try:
                with open("/proc/sys/net/ipv6/conf/%s/disable_ipv6" % key, "w") as f:
                    f.write("1")
            except OSError:
                pass
    except Exception as e:
        log("V400 IPv6 disable skipped: %s" % e)


def _v400_after_install(spec, log):
    _patch_v400_dtb(log)
    _v400_prefer_ipv4(log)
    _install_unit(log)
    _klipperscreen(False, log)
    _stop_screen(spec["abspath"])
    _link_user_config(spec["abspath"], log)
    _move_state(log)
    _v400_enable_remote_screen(log)
    _own_pd()
    _start_screen(log)


def _v400_at_boot(spec, log):
    _check_package(spec["abspath"], log)
    _patch_v400_dtb(log)
    _v400_prefer_ipv4(log)
    changed = _install_unit(log)
    # A FLSun update or a KIAUH run can turn KlipperScreen back on.
    changed = _klipperscreen(False, log) or changed
    changed = _allow_self_update(spec["abspath"], log) or changed
    if _link_state(spec["abspath"])[1] or not _state_moved():
        _stop_screen(spec["abspath"])
        _link_user_config(spec["abspath"], log)
        _move_state(log)
        changed = True
    if not os.path.exists(SHARE_MARKER):
        _stop_screen(spec["abspath"])
        _v400_enable_remote_screen(log)
        changed = True
    _own_pd()
    if changed:
        _restart_screen(spec, log)


def _bind_consoles(log):
    """Binds the kernel consoles helixscreen_v400.service unbound, so tty1
    shows text again (until now only a reboot did)."""
    try:
        names = sorted(os.listdir(VTCONSOLE_DIR))
    except OSError:
        return
    for name in names:
        path = os.path.join(VTCONSOLE_DIR, name, "bind")
        try:
            with open(path) as f:
                if f.read().strip() != "0":
                    continue
            with open(path, "w") as f:
                f.write("1")
            log("Gave the screen back to the text console (%s)" % name)
        except OSError:
            pass


def _v400_before_remove(spec, log):
    _stop_screen(spec["abspath"])
    _remove_unit(log)
    _bind_consoles(log)
    _keep_settings(spec, log)
    _unmove_state(log)
    _klipperscreen(True, log)


# ------------------------------------------------------------ entry points

def after_install(spec, log):
    """After a new install, an update or a rollback."""
    if _model() == "v400":
        _v400_after_install(spec, log)
        return
    _install_boot_script(log)
    _install_unit(log)
    _hold_monitor(log)
    _stop_screen(spec["abspath"])
    _link_user_config(spec["abspath"], log)
    _share_screen(log)
    _move_state(log)
    _own_pd()
    _start_screen(log)
    _remote_screen(True, log)


def at_boot(spec, log):
    """On every FLSUN_Updater run while installed. Moves an older install's
    settings into printer_data with the screen stopped, so HelixScreen
    doesn't save over them halfway."""
    if _model() == "v400":
        _v400_at_boot(spec, log)
        return
    _check_package(spec["abspath"], log)
    changed = _install_boot_script(log)
    changed = _install_unit(log) or changed
    _hold_monitor(log)
    changed = _allow_self_update(spec["abspath"], log) or changed
    if _link_state(spec["abspath"])[1] or _share_state() or not _state_moved():
        _stop_screen(spec["abspath"])
        _link_user_config(spec["abspath"], log)
        _share_screen(log)
        _move_state(log)
        changed = True
    _own_pd()
    if changed:
        _restart_screen(spec, log)
    _remote_screen(True, log)


def before_remove(spec, log):
    if _model() == "v400":
        _v400_before_remove(spec, log)
        return
    _repair_stock_script(log)
    log("Setting the screen to start FLSun's stock screen at boot")
    shutil.copy2(STARTBOOT_FLSUN, STARTBOOT)
    _stop_screen(spec["abspath"])
    _remove_unit(log)
    _release_monitor()
    _keep_settings(spec, log)
    _unmove_state(log)
    if os.path.exists(WIFI_SCRIPT):
        log("Handing Wi-Fi back to FLSun's screen")
        subprocess.call([WIFI_SCRIPT, "flsun"])
        os.remove(WIFI_SCRIPT)
    if not _is_helix_script(STARTBOOT):
        _start_screen(log)
    _remote_screen(False, log)
