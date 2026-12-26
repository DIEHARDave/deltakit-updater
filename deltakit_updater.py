#!/usr/bin/env python3
"""DeltaKit Updater for the FLSun T1 Pro, T1, S1, S1 Pro and V400.

Installs and removes the plugins listed in extra_plugins.moonraker.conf to
match the choices in ~/printer_data/config/deltakit_plugins.cfg, adds their
update manager entries, and repairs the parts of FLSun's system image that
stop Moonraker's update manager from working.

    deltakit_updater.py run        Repair, then install or remove plugins.
                                   Needs root. The deltakit-updater service
                                   runs this at boot, whenever
                                   deltakit_plugins.cfg is saved, and after
                                   Moonraker updates the Updater;
                                   deltakit-updater-usb runs it when a USB
                                   stick is mounted, to apply a
                                   deltakit_recovery.cfg on it.
    deltakit_updater.py web-apply  Install the releases Moonraker downloaded
                                   for type: web plugins. Needs root; run by
                                   the deltakit-updater-web service.
    deltakit_updater.py list       Show the plugins and which are installed.

Until version 0.11 this was FLSUN_Updater, in ~/FLSUN_Updater, with names
starting flsun_updater. The first run of this version moves those to the
DeltaKit names (rename_self); the old ones keep working (a link at
~/FLSUN_Updater, flsun_updater.py, the flsun_updater service).

Standard library only: the T1 Pro has Python 3.7 and no pip.
"""

import argparse
import atexit
import configparser
import contextlib
import fcntl
import glob
import importlib.util
import json
import os
import pwd
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zipfile

REPO_DIR = os.path.dirname(os.path.realpath(__file__))
REGISTRY = os.path.join(REPO_DIR, "extra_plugins.moonraker.conf")
HOOKS_DIR = os.path.join(REPO_DIR, "hooks")
USER = "pi"
USER_PW = pwd.getpwnam(USER)
HOME = USER_PW.pw_dir
# Where the Updater lives, and where it lived before the DeltaKit rename
# (rename_self moves it and leaves a link there).
SELF_DIR = os.path.join(HOME, "deltakit-updater")
SELF_OLD_DIR = os.path.join(HOME, "FLSUN_Updater")
SELF_SCRIPT = "deltakit_updater.py"
DATA_DIR = os.path.join(HOME, "printer_data")
CONFIG_DIR = os.path.join(DATA_DIR, "config")
MOONRAKER_CONF = os.path.join(CONFIG_DIR, "moonraker.conf")
PRINTER_CFG = os.path.join(CONFIG_DIR, "printer.cfg")
# The plugin choices. Printers set up before the DeltaKit rename have
# flsun_plugins.cfg, which rename_self moves here, leaving a note in it;
# until then it is read and written instead (see selection_file).
SELECTION_OLD = os.path.join(CONFIG_DIR, "flsun_plugins.cfg")
SELECTION_NEW = os.path.join(CONFIG_DIR, "deltakit_plugins.cfg")
SELECTION_NOTE = (
    "# Moved to deltakit_plugins.cfg: the DeltaKit Updater reads the plugin\n"
    "# choices from there now. Changes made here are ignored.\n")
# The Updater's Moonraker settings, copied once by install.sh.
SELF_CONF = os.path.join(CONFIG_DIR, "deltakit-updater.conf")
SELF_CONF_OLD = os.path.join(CONFIG_DIR, "flsun_updater.conf")
GENERATED = os.path.join(CONFIG_DIR, "deltakit-updater-plugins.conf")
GENERATED_OLD = os.path.join(CONFIG_DIR, "flsun_updater_plugins.conf")
# Ours, under either name: until ensure_include removes the old one, its
# entries are copies, not a plugin's own.
GENERATED_ALL = (GENERATED, GENERATED_OLD)
ASVC = os.path.join(DATA_DIR, "moonraker.asvc")
STATE = os.path.join(DATA_DIR, "deltakit-updater-state.json")
STATE_OLD = os.path.join(DATA_DIR, "flsun_updater_state.json")
STAGING = os.path.join(DATA_DIR, "deltakit-updater")
STAGING_OLD = os.path.join(DATA_DIR, "flsun_updater")
LOG = os.path.join(DATA_DIR, "logs", "deltakit-updater.log")
LOG_OLD = os.path.join(DATA_DIR, "logs", "flsun_updater.log")
# The Moonraker component; its file name is its config section, [deltakit].
COMPONENT_SRC = os.path.join(REPO_DIR, "moonraker", "deltakit.py")
COMPONENTS_DIR = os.path.join(HOME, "moonraker", "moonraker", "components")
COMPONENT_LINK = os.path.join(COMPONENTS_DIR, "deltakit.py")
COMPONENT_LINK_OLD = os.path.join(COMPONENTS_DIR, "flsun_plugins.py")
COMPONENT_SECTION = "deltakit"
# Moonraker's own repo warns about untracked source files. Keep the linked
# component out of its git status via .git/info/exclude, and drop the entry for
# the component's pre-rename name (flsun_plugins.py).
MOONRAKER_GIT_EXCLUDE = os.path.join(HOME, "moonraker", ".git", "info", "exclude")
COMPONENT_REL = "moonraker/components/deltakit.py"
COMPONENT_REL_OLD = "moonraker/components/flsun_plugins.py"
MACROS_SRC = os.path.join(REPO_DIR, "klipper", "deltakit-updater-macros.cfg")
MACROS_LINK = os.path.join(CONFIG_DIR, "deltakit-updater-macros.cfg")
MACROS_LINK_OLD = os.path.join(CONFIG_DIR, "flsun_updater_macros.cfg")
# The [include] lines of plugins, so printer.cfg stays as FLSun shipped it.
# DeltaKit Klipper's config script copies them for upstream Klipper; a version
# of it that can names this file. The plugins' installers use the file where
# it exists. FLSun's own Klipper doesn't read it.
PLUGIN_INCLUDES = os.path.join(CONFIG_DIR, "deltakit_plugin_includes.cfg")
PLUGIN_INCLUDES_BACKUP = PRINTER_CFG + ".before-plugin-includes"
KLIPPER_CFG_SCRIPT = os.path.join(HOME, "deltakit-klipper", "scripts",
                                  "flsun_klipper_cfg.py")
# What is moved there. [include timelapse.cfg] isn't: FLSun ships that line.
# Any other include is the owner's.
PLUGIN_INCLUDE_NAMES = (
    "deltakit-updater-macros.cfg", "flsun_updater_macros.cfg",
    "flsun_macros/*.cfg", "lanetag_klipper.cfg", "printwarden.cfg",
    "deltakit-usbnic.cfg",
    "pushraker.cfg", "pushraker.cf[g]")
# pushraker checks its include at every boot. A version that doesn't know the
# file would put the line back into printer.cfg and restart Klipper each time.
# ~/pushraker is pushraker's own plugin, FLSUN_pushraker the retired one.
PUSHRAKER_SYNCS = tuple(
    os.path.join(HOME, *path) for path in (
        ("diehard-pushraker", "platform", "flsun", "sync.sh"),
        ("pushraker", "platform", "flsun", "sync.sh"),
        ("FLSUN_pushraker", "sync.sh")))
HOSTS = "/etc/hosts"
# FLSun's camera service waits for /dev/video9, which FLSun's rules make for a
# camera on the printer's own USB ports. Ours do the same behind a USB hub.
CAMERA_RULES = "/etc/udev/rules.d/10-video.rules"
CAMERA_HUB_RULES = "/etc/udev/rules.d/11-deltakit-camera.rules"
PLUGIN_INCLUDES_HEADER = """\
# The [include] lines of plugins, for upstream Klipper (DeltaKit Klipper), which
# reads them when the klipper service starts. The DeltaKit Updater and the
# plugins' installers write this file, so that printer.cfg stays as FLSun
# shipped it. Your own includes and settings go in printer_upstream.cfg.

"""
SAVE_CONFIG_MARK = \
    "#*# <---------------------- SAVE_CONFIG ---------------------->"
# Backups of config files the Updater changes.
BACKUP_SUFFIX = ".deltakit-updater.bak"
# The owner's own Moonraker settings, included as the last line of
# moonraker.conf so they win. ensure_user_conf moves what DeltaKit and
# FLSun didn't ship out of moonraker.conf into it. Zmod uses the same name.
USER_CONF = os.path.join(CONFIG_DIR, "user.moonraker.conf")
# moonraker.conf as it was before ensure_user_conf first moved anything.
USER_CONF_BACKUP = MOONRAKER_CONF + ".before-user-conf"
# FLSun's older layout (the V400): legacy_layout.sh writes this marker.
LEGACY_MARKER = os.path.join(DATA_DIR, ".deltakit_legacy_layout")
# Web clients that Moonraker updates by deleting and re-extracting the folder.
WEB_CLIENTS = [os.path.join(HOME, "mainsail"), os.path.join(HOME, "fluidd")]
# sudo ignores files in sudoers.d whose names contain a dot, so the temporary
# name is inert until the rename.
SUDOERS = "/etc/sudoers.d/zz-deltakit-updater"
SUDOERS_OLD = "/etc/sudoers.d/zz-flsun-updater"
# Recovery without a network: a USB stick with this file turns plugins off.
# FLSun's udev rules mount sticks under ~/printer_data/gcodes (/etc/um);
# HelixScreen mounts them read-only under /mnt/usb. On the V400, FLSun's
# rule runs /usr/sbin/usbmount.sh, which mounts the stick read-write at
# ~/gcode_files/USB-Disk with systemd-mount --no-block.
# The file's name starts with one of these prefixes (the second one from
# before the DeltaKit rename); the done file, the log and the restore folder
# take the same prefix.
RECOVERY_PREFIXES = ("deltakit_", "flsun_")
RECOVERY_FILE = "recovery.cfg"
RECOVERY_DONE = "recovery.done.cfg"
RECOVERY_LOG = "recovery.log"
# A [restore] section in the recovery file puts back a Klipper backup from
# this folder on the stick: <name>.tar.gz and <name>.tar.gz.sha256, made by
# tar from / . Only these paths may be restored.
RESTORE_DIR = "restore"
RESTORE_PATHS = [
    "home/pi/klipper", "home/pi/klippy-env", "home/pi/printer_data/config",
    "home/pi/printer_data/systemd", "home/pi/klipper_config",
    "home/pi/flsun_func", "home/pi/savedVariables1.cfg",
    "home/pi/fan_max_power_value_file", "home/pi/flsun_flag",
    "home/pi/qt/out_linux/tuiconfig.ini", "home/pi/qt/out_linux/syssetting.ini",
    "etc/systemd/system/klipper.service",
]
FLSUN_KLIPPER_DROPIN = \
    "/etc/systemd/system/klipper.service.d/flsun_klipper_upstream.conf"
# The mainboard firmware FLSUN_klipper's upstream Klipper last saw. FLSun's
# Klipper only talks to FLSun's own firmware.
FLSUN_KLIPPER_MCU_VERSION = "/home/pi/printer_data/flsun_klipper_mcu_version"
STOCK_MCU_VERSION = "v0.10.0-439-gdfa5afdf"   # T1 Pro
STOCK_T1_VERSION = "v1.0.6.3"                 # regular T1, as v1.0.6.3-18-g9d78b20
# Installed from system/: the file's name there, where it goes, and the
# models it is for (empty: all).
SYSTEMD = "/etc/systemd/system"
UNITS = [
    ("deltakit-updater.service", SYSTEMD + "/deltakit-updater.service", ()),
    ("deltakit-updater.path", SYSTEMD + "/deltakit-updater.path", ()),
    ("deltakit-updater-web.service",
     SYSTEMD + "/deltakit-updater-web.service", ()),
    ("deltakit-updater-usb.service",
     SYSTEMD + "/deltakit-updater-usb.service", ()),
    # The status page of an upgrade on the touchscreen (screen_status.py).
    ("deltakit-screen.service", SYSTEMD + "/deltakit-screen.service", ()),
    ("deltakit-screen-boot.service",
     SYSTEMD + "/deltakit-screen-boot.service", ()),
    # FLSun's mount units on the T1 and S1: usb-mount@ for a partition,
    # u-mount@ for a stick without a partition table.
    ("usb-mount-dropin.conf",
     SYSTEMD + "/usb-mount@.service.d/deltakit-updater.conf", ("t1", "s1")),
    ("usb-mount-dropin.conf",
     SYSTEMD + "/u-mount@.service.d/deltakit-updater.conf", ("t1", "s1")),
    # The V400 has no mount unit to hook into: a udev rule of our own
    # starts deltakit-updater-usb.service, which waits for FLSun's mount.
    ("deltakit-updater-usb.rules",
     "/etc/udev/rules.d/99-deltakit-updater-usb.rules", ("v400",)),
]
# Units kept enabled. The service and the web service also answer to their
# names from before the DeltaKit rename (Alias= in their [Install]).
UNITS_ENABLED = ("deltakit-updater.service", "deltakit-updater.path",
                 "deltakit-updater-web.service",
                 "deltakit-screen-boot.service")
# The units' files from before the DeltaKit rename, which ensure_units
# removes. The old service may be the one running this; it is never
# stopped, only disabled.
UNITS_OLD = [
    SYSTEMD + "/flsun_updater.path",
    SYSTEMD + "/flsun_updater.service",
    SYSTEMD + "/flsun_updater_web.service",
    SYSTEMD + "/flsun_updater_usb.service",
    SYSTEMD + "/usb-mount@.service.d/flsun_updater.conf",
    SYSTEMD + "/u-mount@.service.d/flsun_updater.conf",
    "/etc/udev/rules.d/99-flsun-updater-usb.rules",
]
# How long the usb command waits for a stick to be mounted (seconds).
USB_MOUNT_WAIT = 30
# A run started by the code from before the DeltaKit rename takes the old
# lock; both are taken, so the two never run at once.
LOCKS = ("/run/deltakit-updater.lock", "/run/flsun_updater.lock")
WEB_LOCKS = ("/run/deltakit-updater-web.lock", "/run/flsun_updater_web.lock")
MOONRAKER = "http://127.0.0.1:7125"
# FLSun's image boots with a stale clock; a time before this isn't real.
CLOCK_VALID_AFTER = 1790000000  # 2026-09-21
# Plugin names (as in Kiln OS and Zmod, hyphens allowed: diehard-pushraker)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# The Updater's own names, old and new; the registry never lists it.
SELF_NAMES = ("flsun_updater", "deltakit-updater")
# Registry options only the Updater reads: deltakit_<option>, or the older
# flsun_<option>. Neither reaches Moonraker.
OPTION_PREFIXES = ("deltakit_", "flsun_")
# Models for the registry's deltakit_models option (printer_model()).
MODELS = ("t1", "s1", "v400")
# FLSun's printer names: product.ini on the S1s (the T1s have none), and
# printername.cfg in the V400's old folder layout (~/klipper_config).
PRODUCT_INI = os.path.join(HOME, "qt", "out_linux", "product.ini")
PRINTERNAME_CFGS = [os.path.join(CONFIG_DIR, "printername.cfg"),
                    os.path.join(HOME, "klipper_config", "printer_1",
                                 "printername.cfg")]
# Backup names on a USB stick (restore_backup)
BACKUP_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_]*$")
GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
USER_ENV = {
    "HOME": HOME,
    "USER": USER,
    "LOGNAME": USER,
    "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
    "LANG": "C.UTF-8",
    "TERM": "dumb",
}

_log_file = None
_collect = None  # web-apply returns its log lines to Moonraker
# Set by a step that changed Moonraker's config: sync_plugins restarts
# Moonraker once for all of them (or cmd_run, if sync_plugins didn't).
_moonraker_restart = False
# The install log on the touchscreen (screen_log.ScreenLog), while one is up.
_screen = None


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    if _log_file is not None:
        _log_file.write(line + "\n")
        _log_file.flush()
    if _collect is not None:
        _collect.append(msg)
    if _screen is not None:
        _screen.add(msg)


def open_log():
    global _log_file
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    # The log from before the DeltaKit rename carries on under the new name.
    if os.path.isfile(LOG_OLD) and not os.path.lexists(LOG):
        os.rename(LOG_OLD, LOG)
        if os.path.isfile(LOG_OLD + ".1") and not os.path.lexists(LOG + ".1"):
            os.rename(LOG_OLD + ".1", LOG + ".1")
    if os.path.exists(LOG) and os.path.getsize(LOG) > 512 * 1024:
        os.replace(LOG, LOG + ".1")
    _log_file = open(LOG, "a")
    os.chown(LOG, USER_PW.pw_uid, USER_PW.pw_gid)


def require_root(command):
    if os.geteuid() != 0:
        sys.exit("%s %s needs root: sudo %s %s"
                 % (SELF_SCRIPT, command, sys.argv[0], command))


def give_to_user(path):
    os.chown(path, USER_PW.pw_uid, USER_PW.pw_gid)


def write_if_changed(path, text):
    """Writes text to path as the pi user's file; returns True if it changed."""
    try:
        with open(path) as f:
            if f.read() == text:
                return False
    except FileNotFoundError:
        pass
    with open(path, "w") as f:
        f.write(text)
    give_to_user(path)
    return True


def run(cmd):
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         universal_newlines=True)
    if res.returncode != 0:
        raise RuntimeError("%s failed: %s" % (" ".join(cmd), res.stdout.strip()))


def run_logged(cmd, cwd=None, as_user=False):
    """Runs cmd, copying its output to the log; returns True on success."""
    if as_user:
        cmd = ["runuser", "-u", USER, "--"] + cmd
    env = USER_ENV if as_user else None
    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, errors="replace")
    except OSError as e:
        log("  could not run %s: %s" % (cmd[0], e))
        return False
    for line in proc.stdout:
        line = ANSI_RE.sub("", line.rstrip())
        if line:
            log("  | " + line)
    return proc.wait() == 0


def user_output(cmd, cwd):
    # As pi, so that git trusts pi's checkouts.
    if os.geteuid() != USER_PW.pw_uid:
        cmd = ["runuser", "-u", USER, "--"] + cmd
    res = subprocess.run(
        cmd, cwd=cwd, env=USER_ENV,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, universal_newlines=True)
    return res.stdout.strip() if res.returncode == 0 else None


def take_lock(paths):
    locks = []
    for path in paths:
        lock = open(path, "w")
        fcntl.flock(lock, fcntl.LOCK_EX)  # one at a time; others wait
        locks.append(lock)
    return locks


# ---------------------------------------------------------------- Moonraker

def moonraker(method, path, timeout=10):
    req = urllib.request.Request(MOONRAKER + path, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())["result"]


def wait_moonraker(limit):
    deadline = time.time() + limit
    while True:
        try:
            moonraker("GET", "/server/info")
            return True
        except (OSError, ValueError, KeyError):
            if time.time() > deadline:
                return False
            time.sleep(5)


def print_state():
    try:
        res = moonraker("GET", "/printer/objects/query?print_stats=state")
        return res["status"]["print_stats"]["state"]
    except (OSError, ValueError, KeyError):
        return None


def wait_until_idle():
    """Plugin installers restart Klipper or the screen."""
    waiting = False
    while print_state() in ("printing", "paused"):
        if not waiting:
            log("A print is running; waiting for it to finish")
            waiting = True
        time.sleep(60)


def restart_service(name):
    global _moonraker_restart
    log("Restarting " + name)
    subprocess.call(["systemctl", "restart", name])
    if name == "moonraker":
        _moonraker_restart = False


# ------------------------------------------------------------ system repairs

def fix_hosts():
    """sudo prints 'unable to resolve host' on every call without the
    hostname. FLSun's V400 image has no localhost either: the name goes to
    the network's DNS, which may answer with another machine, and timelapse
    frames, fetched from http://localhost, stay empty."""
    with open(HOSTS) as f:
        text = f.read()
    names = set()
    for line in text.splitlines():
        names.update(line.split("#", 1)[0].split()[1:])
    for address, name in (("127.0.0.1", "localhost"),
                          ("127.0.1.1", socket.gethostname())):
        if name in names:
            continue
        log("Adding %s to %s" % (name, HOSTS))
        if text and not text.endswith("\n"):
            text += "\n"
        text += "%s\t%s\n" % (address, name)
        with open(HOSTS, "w") as f:
            f.write(text)


def fix_failed_units():
    """Three of FLSun's boot services fail on every boot and show up in
    `systemctl --failed`. Each is only touched while its fault is there, so
    a FLSun firmware update that fixes one gets it back."""
    def unit_enabled(name):
        return subprocess.call(["systemctl", "-q", "is-enabled", name],
                               stderr=subprocess.DEVNULL) == 0

    # adbd.service starts /etc/init.d/adbd.sh, which FLSun deleted.
    if unit_enabled("adbd.service") and not os.path.exists("/etc/init.d/adbd.sh"):
        log("Disabling adbd.service: its script /etc/init.d/adbd.sh is missing")
        subprocess.call(["systemctl", "disable", "--now", "-q", "adbd.service"])
        subprocess.call(["systemctl", "reset-failed", "adbd.service"])

    # FLSun's /etc/monitor has a syntax error, so it exits at once and
    # systemd restarts it every second until it gives up.
    if (unit_enabled("monitor.service") and os.path.exists("/etc/monitor")
            and subprocess.call(["bash", "-n", "/etc/monitor"],
                                stderr=subprocess.DEVNULL) != 0):
        log("Disabling monitor.service: FLSun's /etc/monitor has a syntax error")
        subprocess.call(["systemctl", "disable", "--now", "-q", "monitor.service"])
        subprocess.call(["systemctl", "reset-failed", "monitor.service"])

    # /etc/modules lists Raspberry Pi drivers, which this board doesn't have,
    # so systemd-modules-load fails.
    try:
        with open("/etc/modules") as f:
            lines = f.read().splitlines(True)
    except OSError:
        return
    # Any bcm2835 driver; FLSun's file has "bcm2835-v412", a typo for v4l2.
    pi_driver = re.compile(r"^\s*(snd[-_])?bcm2835\S*\s*$")
    if any(pi_driver.match(l) for l in lines):
        log("Commenting out Raspberry Pi drivers in /etc/modules")
        if not os.path.exists("/etc/modules.flsun"):
            shutil.copy2("/etc/modules", "/etc/modules.flsun")
        with open("/etc/modules", "w") as f:
            f.writelines("# " + l if pi_driver.match(l) else l for l in lines)
        subprocess.call(["systemctl", "reset-failed", "systemd-modules-load.service"])
        subprocess.call(["systemctl", "restart", "systemd-modules-load.service"])


def camera_hub_rules(text):
    """FLSun's /dev/video9 rules, for hubs on the same ports: 3-1.3:1.0 is a
    camera on port 3-1.3, 3-1.3.2:1.0 one on port 2 of a hub there. A camera
    on the printer's own port keeps the name if there are two."""
    ports = []
    for line in text.splitlines():
        port = re.search(r'KERNELS=="(\d+-[\d.]+):1\.0"', line)
        if (port and not line.lstrip().startswith("#")
                and 'SYMLINK+="video9"' in line and port.group(1) not in ports):
            ports.append(port.group(1))
    if not ports:
        return ""
    return ("# Written by the DeltaKit Updater: starts a camera that is plugged "
            "into a USB\n# hub. FLSun's 10-video.rules only knows the printer's "
            "own ports.\n" + "".join(
                'SUBSYSTEM=="video4linux", ATTR{index}=="0", '
                'KERNELS=="%s.*:1.0", MODE="0777", '
                'OPTIONS+="link_priority=-10", SYMLINK+="video9"\n' % port
                for port in ports))


def fix_camera_hub():
    try:
        with open(CAMERA_RULES) as f:
            rules = camera_hub_rules(f.read())
    except FileNotFoundError:
        return      # the V400
    if not rules:
        return
    with contextlib.suppress(FileNotFoundError):
        with open(CAMERA_HUB_RULES) as f:
            if f.read() == rules:
                return
    log("Letting the camera work behind a USB hub (%s)" % CAMERA_HUB_RULES)
    with open(CAMERA_HUB_RULES, "w") as f:
        f.write(rules)
    run(["udevadm", "control", "--reload"])
    # For a camera that is plugged in now
    run(["udevadm", "trigger", "--action=change",
         "--subsystem-match=video4linux"])


def fix_moonraker_packages():
    """Moonraker updates compile Python packages on the printer unless pip
    has builds of them. DeltaKit Moonraker's installer sets that up; this
    does it for printers where it was installed before it did."""
    path = os.path.join(HOME, "deltakit-moonraker")
    script = os.path.join(path, "keep_packages.sh")
    if os.path.isfile(script) and not run_logged(
            ["bash", script], cwd=path, as_user=True):
        log("Could not set up Moonraker's prebuilt packages; trying again "
            "at the next run")


def fix_certificates():
    if glob.glob("/etc/ssl/certs/*.0"):
        return
    log("Rebuilding the certificate links")
    run_logged(["update-ca-certificates", "--fresh"])


def check_git():
    if not os.access("/usr/lib/git-core/git-remote-https", os.X_OK):
        log("WARNING: git has no https support; run "
            "~/deltakit-updater/install.sh again to restore it")


def fix_web_clients():
    """FLSun ships ~/mainsail owned by root, but Moonraker runs as pi and
    updates a web client by deleting and re-extracting its folder."""
    uid, gid = USER_PW.pw_uid, USER_PW.pw_gid
    for client in WEB_CLIENTS:
        if not os.path.isdir(client) or os.path.islink(client):
            continue
        paths = [client]
        for root, dirs, files in os.walk(client):
            paths.extend(os.path.join(root, n) for n in dirs + files)
        wrong = [p for p in paths if os.lstat(p).st_uid != uid]
        if not wrong:
            continue
        log("Giving %s to %s so the update manager can update it"
            % (client, USER))
        for p in wrong:
            os.lchown(p, uid, gid)


def fix_nginx_logs():
    """FLSun's Mainsail site has "error_log off;" in its webcam locations.
    nginx has no "off" for error_log, so it logs to a file named "off" in
    its prefix, /usr/share/nginx/off. While the camera is unplugged or
    restarting, every snapshot request adds a line, about 30 MB a day, and
    nothing rotates or removes that file."""
    sites = "/etc/nginx/sites-available"
    pattern = re.compile(r"^(\s*)error_log\s+off\s*;", re.M)
    changed = {}
    try:
        names = sorted(os.listdir(sites))
    except OSError:
        return
    for name in names:
        path = os.path.join(sites, name)
        if ".bak" in name or not os.path.isfile(path):
            continue
        with open(path) as f:
            text = f.read()
        fixed = pattern.sub(r"\1error_log /dev/null crit;", text)
        if fixed != text:
            changed[path] = text
            with open(path, "w") as f:
                f.write(fixed)
    if changed:
        test = subprocess.run(["nginx", "-t"], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)
        if test.returncode != 0:
            for path, text in changed.items():
                with open(path, "w") as f:
                    f.write(text)
            log("nginx rejected the error_log fix, so it was undone:\n"
                + test.stdout.strip())
            return
        log("Stopped nginx logging webcam errors to /usr/share/nginx/off "
            "(\"error_log off;\" in %s)"
            % ", ".join(os.path.basename(p) for p in changed))
        subprocess.call(["systemctl", "reload", "nginx"])
    for name in names:
        path = os.path.join(sites, name)
        if ".bak" in name or not os.path.isfile(path):
            continue
        with open(path) as f:
            if pattern.search(f.read()):
                return  # still in use; nginx would only reopen it
    off = "/usr/share/nginx/off"
    if os.path.isfile(off):
        size = os.path.getsize(off)
        os.remove(off)
        log("Removed %s (%.0f MB of webcam errors)" % (off, size / 1048576))


def fix_old_logs():
    """FLSun's Klipper rotates klippy.log at 50 MB into klippy.log.1 to .3.
    Upstream Klipper names its old logs by date instead, so after the switch
    those three stay behind, 150 MB that never changes. FLSun's
    /etc/check_log empties the whole logs folder at boot once it passes
    200 MB, which they bring close. Numbered logs untouched for a week are
    removed; FLSun's Klipper rewrites them far more often while in use."""
    week_ago = time.time() - 7 * 86400
    removed = 0
    for path in glob.glob(os.path.join(DATA_DIR, "logs", "klippy.log.[0-9]")):
        if os.path.getmtime(path) < week_ago:
            removed += os.path.getsize(path)
            os.remove(path)
    if removed:
        log("Removed old klippy.log.1 to .3 (%.0f MB)" % (removed / 1048576))


CONFIG_BACKUP_RE = re.compile(r"^(.+)-(\d{8}_\d{6})\.cfg$")
CONFIG_BACKUPS_KEPT = 5


def fix_config_backups():
    """Klipper's SAVE_CONFIG copies the config to <name>-YYYYMMDD_HHMMSS.cfg
    each time and never removes old copies; FLSun's image arrives with
    dozens from factory calibration. Only the newest five of each config
    (printer.cfg, printer_upstream.cfg, ...) are kept."""
    groups = {}
    for name in os.listdir(CONFIG_DIR):
        m = CONFIG_BACKUP_RE.match(name)
        if m and os.path.isfile(os.path.join(CONFIG_DIR, name)):
            groups.setdefault(m.group(1), []).append((m.group(2), name))
    for base, items in sorted(groups.items()):
        old = sorted(items)[:-CONFIG_BACKUPS_KEPT]
        for _stamp, name in old:
            os.remove(os.path.join(CONFIG_DIR, name))
        if old:
            log("Removed %d old %s.cfg backups (kept the newest %d)"
                % (len(old), base, CONFIG_BACKUPS_KEPT))


def fix_refresh_times():
    """Repairs updaters that last checked for updates while the clock was
    wrong. A check made with the clock in the future leaves a refresh time
    that the next automatic check waits for, for years, and certificates
    looked expired then, so it failed anyway."""
    if time.time() < CLOCK_VALID_AFTER:
        log("The clock looks wrong; not checking the update manager")
        return
    if not wait_moonraker(300):
        log("Moonraker is not answering; not checking the update manager")
        return
    try:
        stored = moonraker("GET",
                           "/server/database/item?namespace=update_manager")
        stored = stored.get("value") or {}
        status = moonraker("GET", "/machine/update/status")["version_info"]
    except (OSError, ValueError, KeyError) as e:
        log("Could not read the update manager's state: %s" % e)
        return
    now = time.time()
    names = []
    for name, info in status.items():
        saved = stored.get(name)
        future = (isinstance(saved, dict)
                  and saved.get("last_refresh_time", 0) > now + 3600)
        cert_error = "certificate" in str(info.get("last_error", "")).lower()
        if future or cert_error:
            names.append(name)
    for name in names:
        log("Checking %s for updates again (last check failed or had the "
            "wrong time)" % name)
        path = "/machine/update/refresh?name=" + urllib.parse.quote(name)
        for attempt in range(10):
            try:
                moonraker("POST", path, timeout=180)
                break
            except urllib.error.HTTPError as e:
                if e.code != 503:  # 503: busy or its own first check
                    log("  refresh failed: HTTP %d" % e.code)
                    break
            except (OSError, ValueError) as e:
                log("  refresh failed: %s" % e)
                break
            time.sleep(30)


def ensure_units():
    """Installs the Updater's systemd units from the repo, so that an
    update from the update manager also brings new or changed units, and
    removes the ones from before the DeltaKit rename."""
    if REPO_DIR != SELF_DIR:
        # The units run ~/deltakit-updater/deltakit_updater.py.
        log("Not installing the services: the Updater is in %s, not %s"
            % (REPO_DIR, SELF_DIR))
        return
    changed, paths, rules = remove_old_units(), [], False
    model = printer_model()
    for unit, dst, models in UNITS:
        if models and model not in models:
            continue
        src = os.path.join(REPO_DIR, "system", unit)
        with open(src) as f:
            text = f.read()
        try:
            with open(dst) as f:
                if f.read() == text:
                    continue
        except FileNotFoundError:
            pass
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        os.chmod(dst, 0o644)
        log("Installed " + dst)
        changed = True
        if unit.endswith(".path"):
            paths.append(unit)
        rules = rules or unit.endswith(".rules")
    if changed:
        subprocess.call(["systemctl", "daemon-reload"])
    if rules or changed:
        subprocess.call(["udevadm", "control", "--reload"])
    for unit in UNITS_ENABLED:
        if subprocess.call(["systemctl", "-q", "is-enabled", unit],
                           stderr=subprocess.DEVNULL) != 0:
            log("Enabling " + unit)
            subprocess.call(["systemctl", "enable", "-q", unit])
            if unit.endswith(".path") and unit not in paths:
                paths.append(unit)
    for unit in paths:
        # A path unit watches what it was started with until restarted.
        subprocess.call(["systemctl", "restart", unit])


def remove_old_units():
    """Removes the units from before the DeltaKit rename. Returns True if
    any was there."""
    found = [u for u in UNITS_OLD if os.path.lexists(u)
             and not os.path.islink(u)]   # a link is the new unit's Alias=
    if not found:
        return False
    for path in found:
        name = os.path.basename(path)
        if name.endswith(".path"):
            subprocess.call(["systemctl", "disable", "--now", "-q", name])
        elif name.endswith(".service") and path.startswith(SYSTEMD + "/fl"):
            # Never --now: it may be the service running this.
            subprocess.call(["systemctl", "disable", "-q", name],
                            stderr=subprocess.DEVNULL)
        os.remove(path)
        log("Removed %s (renamed for DeltaKit)" % path)
    return True


def ensure_component():
    """Links the Moonraker component behind the plugin macros and type: web
    updates. Returns True if Moonraker needs a restart to load it."""
    if not os.path.isdir(COMPONENTS_DIR):
        log("WARNING: Moonraker's components folder not found; the plugin "
            "macros and type: web updates won't work")
        return False
    changed = False
    if os.path.realpath(COMPONENT_LINK) != COMPONENT_SRC:
        replace_link(COMPONENT_SRC, COMPONENT_LINK)
        log("Linked the Moonraker component")
        changed = True
    # Its name before the DeltaKit rename, [flsun_plugins]
    if os.path.islink(COMPONENT_LINK_OLD):
        os.remove(COMPONENT_LINK_OLD)
        log("Removed the Moonraker component's old name, flsun_plugins")
        changed = True
    exclude_component()
    return changed


def exclude_component():
    """Keep the linked component out of Moonraker's own git status, so its
    update_manager stops warning about an untracked source file. Also drops the
    entry for the component's pre-rename name. No Moonraker restart needed."""
    info = os.path.dirname(MOONRAKER_GIT_EXCLUDE)
    if not os.path.isdir(info):
        return
    try:
        with open(MOONRAKER_GIT_EXCLUDE, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    out = [l for l in lines if l.strip() != COMPONENT_REL_OLD]
    if COMPONENT_REL not in (l.strip() for l in out):
        out.append(COMPONENT_REL)
    if out != lines:
        with open(MOONRAKER_GIT_EXCLUDE, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
    # This runs as root: a file it created would be root's, and the
    # Moonraker repo's owner (pi) then can't write to it (plugins' own
    # installers add their lines as pi). Give it the folder's owner, which
    # also mends a file an earlier version left as root's.
    with contextlib.suppress(OSError):
        owner = os.stat(info)
        st = os.stat(MOONRAKER_GIT_EXCLUDE)
        if (st.st_uid, st.st_gid) != (owner.st_uid, owner.st_gid):
            os.chown(MOONRAKER_GIT_EXCLUDE, owner.st_uid, owner.st_gid)


def replace_link(src, link):
    tmp = link + ".tmp"
    with contextlib.suppress(FileNotFoundError):
        os.remove(tmp)
    os.symlink(src, tmp)
    os.lchown(tmp, USER_PW.pw_uid, USER_PW.pw_gid)
    os.replace(tmp, link)


def moonraker_started():
    """When the running Moonraker started (time.time() scale), or None.
    From the process's start in clock ticks after boot, so it's right even
    if Moonraker started before the clock was set."""
    try:
        res = subprocess.run(
            ["systemctl", "show", "-p", "MainPID", "--value", "moonraker"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            universal_newlines=True)
        pid = int(res.stdout.strip() or 0)
        if pid <= 0:
            return None
        with open("/proc/%d/stat" % pid) as f:
            # The fields after the command name: starttime is field 22.
            start_ticks = int(f.read().rsplit(")", 1)[1].split()[19])
        with open("/proc/uptime") as f:
            uptime = float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return time.time() - (uptime - start_ticks / os.sysconf("SC_CLK_TCK"))


def component_outdated():
    """True if the component changed after Moonraker started: Moonraker
    updated the Updater, and the component is a link, so Moonraker still
    runs the old one."""
    started = moonraker_started()
    if started is None:
        return False
    return os.path.getmtime(COMPONENT_SRC) > started + 2


# ------------------------------------------------------------------ plugins

def expand(path):
    if path == "~" or path.startswith("~/"):
        return HOME + path[1:]
    return path


def printer_model():
    """"v400", "s1" (S1 and S1 Pro) or "t1" (T1 Pro and T1). The V400
    names itself in printername.cfg ("Flsun-V400"); the S1s in product.ini,
    which the T1s don't have."""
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
    if m and m.group(1).lower().startswith("s1"):
        return "s1"
    return "t1"


def fits_model(p, model):
    """A plugin with no deltakit_models fits every model."""
    return not p["models"] or model in p["models"]


def selection_file():
    """deltakit_plugins.cfg, or flsun_plugins.cfg on a printer that has
    only that one, before rename_self moves it."""
    if not os.path.exists(SELECTION_NEW) and os.path.isfile(SELECTION_OLD):
        with open(SELECTION_OLD, errors="replace") as f:
            if f.read() != SELECTION_NOTE:
                return SELECTION_OLD
    return SELECTION_NEW


def opt(o, key, default=None):
    """Registry option deltakit_<key>, or flsun_<key>."""
    for prefix in OPTION_PREFIXES:
        if prefix + key in o:
            return o[prefix + key]
    return default


def plugin_url(p):
    if p["kind"] == "web":
        return "https://github.com/%s (releases)" % p["repo"]
    return re.sub(r"\.git$", "", p["repo"])


def load_registry():
    """Reads extra_plugins.moonraker.conf: Moonraker [update_manager]
    sections, plus deltakit_* (or flsun_*) options that only the Updater
    reads."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    with open(REGISTRY) as f:
        parser.read_file(f)
    plugins = []
    for section in parser.sections():
        m = re.match(r"update_manager\s+(\S+)$", section)
        o = dict(parser.items(section))
        name = m.group(1) if m else ""
        path = os.path.realpath(expand(o.get("path", "")))
        hook = opt(o, "hook")
        former_names = opt(o, "former_name", "").split()
        models = opt(o, "models", "").lower().split()
        # Not realpath: once moved, the old path is a link to the new one.
        former_paths = [os.path.normpath(expand(f))
                        for f in opt(o, "former_path", "").split()]
        kind = {"git_repo": "git", "web": "web"}.get(o.get("type"))
        if kind == "git":
            repo, ok = o.get("origin", ""), bool(o.get("origin"))
        else:
            repo = o.get("repo", "")
            ok = (bool(GITHUB_REPO_RE.match(repo))
                  and bool(o.get("asset_name"))
                  and o.get("channel", "stable") in ("stable", "beta"))
        if (not m or not NAME_RE.match(name) or name in SELF_NAMES
                or kind is None or not ok or not path.startswith(HOME + "/")
                or opt(o, "owner", USER) not in (USER, "root")
                or not all(NAME_RE.match(f) for f in former_names)
                or not all(m in MODELS for m in models)
                or not all(f.startswith(HOME + "/") and f != path
                           and f != os.path.normpath(expand(o.get("path", "")))
                           for f in former_paths)
                or (hook and not os.path.isfile(
                    os.path.join(HOOKS_DIR, hook + ".py")))):
            log("Skipping an invalid entry in %s: [%s]"
                % (os.path.basename(REGISTRY), section))
            continue
        plugins.append({
            "kind": kind,
            "name": name,
            "title": opt(o, "title", name),
            "description": opt(o, "description", ""),
            "repo": repo,
            "path": o["path"],
            "abspath": path,
            "branch": o.get("primary_branch", "master"),
            "channel": o.get("channel", "stable"),
            "asset_name": o.get("asset_name"),
            "persistent_files": [
                pf.strip().strip("/") for pf in
                o.get("persistent_files", "").splitlines() if pf.strip()],
            "install": opt(o, "install", "install.sh"),
            "uninstall": opt(o, "uninstall", "uninstall.sh"),
            "owner": opt(o, "owner", USER),
            "hook": hook,
            # Listed only where it's installed (or chosen), so it can be
            # turned off there; hidden everywhere else.
            "retired": opt(o, "retired", "").strip().lower() in ("yes", "true", "1"),
            # A long install (or removal): its log is shown on the
            # touchscreen while it runs (see screen_log_shown).
            "screen_log": opt(o, "screen_log", "").strip().lower() in ("yes", "true", "1"),
            # A retired plugin's successor: where the old one is on, the
            # next run removes it and installs this one instead.
            "replaced_by": opt(o, "replaced_by", "").strip() or None,
            # Updates itself once installed: the entry is only used to
            # find the first release, never written for Moonraker.
            "self_updates": opt(o, "self_updates", "").strip().lower() in ("yes", "true", "1"),
            # Git URLs the repo had before a rename on GitHub: clones still
            # on one of them count as this plugin and are moved to origin.
            "former": [u.strip() for u in
                       opt(o, "former_origin", "").split() if u.strip()],
            # The plugin's names and folders before a rename on the printer:
            # the next run moves the folder (leaving a link at the old
            # path) and carries its choice, state and update settings over,
            # without reinstalling (see fix_renamed_plugins).
            "former_names": former_names,
            # The printers it is offered on; empty for all of them.
            "models": models,
            "former_paths": former_paths,
            # What Moonraker gets: the section without the Updater's options.
            "moonraker": [(k, v) for k, v in parser.items(section)
                          if not k.startswith(OPTION_PREFIXES)],
        })
    return plugins


def load_state():
    state = {}
    for path in (STATE, STATE_OLD):
        try:
            with open(path) as f:
                state = json.load(f)
            break
        except FileNotFoundError:
            continue
        except ValueError:
            break
    state.setdefault("installed", {})
    # Plugins whose install failed: tried again at the next run (a clone
    # left behind by a failed install doesn't count as installed).
    state.setdefault("failed", {})
    return state


def save_state(state):
    write_if_changed(STATE, json.dumps(state, indent=2, sort_keys=True) + "\n")


def update_header_re(name, commented=False):
    return re.compile(r"^%s\[update_manager\s+(client\s+)?%s\]\s*$"
                      % ("#" if commented else "", re.escape(name)))


def own_update_file(name):
    """The config file other than ours that declares [update_manager name],
    e.g. one a plugin's installer added, or None. A section switched off
    with updates: no (commented out with #) counts too. Moonraker refuses
    to start when a section is declared twice."""
    active, commented = update_header_re(name), update_header_re(name, True)
    for path in sorted(glob.glob(os.path.join(CONFIG_DIR, "*.conf"))):
        if path in GENERATED_ALL:
            continue
        try:
            with open(path, errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        if any(active.match(l) or commented.match(l) for l in lines):
            return path
    return None


def update_block(lines, name, commented):
    """(first, end) line indexes of the [update_manager name] section, as
    written or commented out with #, or None."""
    header = update_header_re(name, commented)
    for i, line in enumerate(lines):
        if not header.match(line):
            continue
        j = i + 1
        while j < len(lines):
            t = lines[j].strip()
            if commented:
                if not t.startswith("#") or t.startswith("#["):
                    break
            elif t.startswith(("[", "#[")):
                break
            j += 1
        while j > i + 1 and not lines[j - 1].strip():
            j -= 1
        return i, j
    return None


def set_own_entry(path, name, enabled):
    """Comments a plugin's own update manager section out (updates: no in
    deltakit_plugins.cfg) or back in. Returns True if the file changed."""
    with open(path, errors="replace") as f:
        lines = f.read().split("\n")
    block = update_block(lines, name, commented=enabled)
    if not block:
        return False
    for k in range(*block):
        if enabled:
            if lines[k].startswith("#"):
                lines[k] = lines[k][1:]
        elif lines[k].strip():
            lines[k] = "#" + lines[k]
    with open(path, "w") as f:
        f.write("\n".join(lines))
    give_to_user(path)
    log("Updates for %s turned %s in %s"
        % (name, "on" if enabled else "off", os.path.basename(path)))
    return True


def release_info(root):
    try:
        with open(os.path.join(root, "release_info.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def is_installed(p, state):
    if p["name"] in state["installed"]:
        return True
    if p["name"] in state.get("failed", {}):
        return False
    if p["kind"] == "web":
        # Installed by hand from the same project's release.
        info = release_info(p["abspath"]) or {}
        found = "%s/%s" % (info.get("project_owner"), info.get("project_name"))
        return found.lower() == p["repo"].lower()
    # Cloned by hand, before the Updater.
    if not os.path.isdir(os.path.join(p["abspath"], ".git")):
        return False
    origin = user_output(["git", "remote", "get-url", "origin"], p["abspath"])
    return origin is not None and is_plugin_repo(origin, p)


def read_selection():
    """Returns ({name: bool}, {name: channel}), or (None, {}) if the file
    doesn't exist yet. Raises configparser.Error if it can't be read."""
    selection = selection_file()
    if not os.path.exists(selection):
        return None, {}
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(selection)
    choices, channels = {}, {}
    if parser.has_section("plugins"):
        for name in parser.options("plugins"):
            try:
                choices[name] = parser.getboolean("plugins", name)
            except ValueError:
                log("%s: '%s' is not yes or no; leaving it as it is"
                    % (os.path.basename(selection), name))
    for section in parser.sections():
        value = parser.get(section, "channel", fallback="").strip().lower()
        if value in ("stable", "beta"):
            channels[section] = value
        elif value:
            log("%s: [%s] channel must be stable or beta"
                % (os.path.basename(selection), section))
    return choices, channels


def read_updates_off():
    """The plugins set to no in the choices file's [updates] section: the
    update manager doesn't list them."""
    selection = selection_file()
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(selection)
    except configparser.Error:
        return set()
    off = set()
    if parser.has_section("updates"):
        for name in parser.options("updates"):
            try:
                if not parser.getboolean("updates", name):
                    off.add(name)
            except ValueError:
                log("%s: [updates] '%s' is not yes or no; updates stay on"
                    % (os.path.basename(selection), name))
    return off


WEB_UIS = ("mainsail", "fluidd")


def read_web_port80():
    """The web interface deltakit_plugins.cfg's [web] section puts on port 80
    (mainsail or fluidd); the other one is on port 81."""
    selection = selection_file()
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(selection)
    except configparser.Error:
        return WEB_UIS[0]
    value = parser.get("web", "port_80", fallback="").strip().lower()
    if value and value not in WEB_UIS:
        log("%s: [web] port_80 must be mainsail or fluidd; using mainsail"
            % os.path.basename(selection))
    return value if value in WEB_UIS else WEB_UIS[0]


def read_screen_log():
    """deltakit_plugins.cfg's [screen] log: whether the long installs show
    their log on the touchscreen (yes, the default) or not."""
    selection = selection_file()
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(selection)
        return parser.getboolean("screen", "log", fallback=True)
    except configparser.Error:
        return True
    except ValueError:
        log("%s: [screen] log must be yes or no; using yes"
            % os.path.basename(selection))
        return True


def write_selection(plugins, choices, channels, updates_off=(),
                    web_port80=WEB_UIS[0], screen_log=True):
    lines = [
        "# DeltaKit Updater: choose which plugins are installed on this printer.",
        "# Set a plugin to yes to install it or no to remove it, then save.",
        "# The printer makes the change right away, or after the current print",
        "# finishes. Progress is logged in logs/deltakit-updater.log.",
        "#",
        "# The Updater adds new plugins here as they are published. It keeps",
        "# your choices but not comments you add.",
        "",
        "[plugins]",
    ]
    for p in plugins:
        lines += [
            "# %s: %s" % (p["title"], p.get("description", "")),
            "# " + plugin_url(p),
            "%s: %s" % (p["name"], "yes" if choices[p["name"]] else "no"),
            "",
        ]
    lines += [
        "[updates]",
        "# Updates in Mainsail's and Fluidd's update manager, for each",
        "# installed plugin: yes (listed) or no (left out). The PLUGINS macro",
        "# sets these too.",
    ]
    lines += ["%s: %s" % (p["name"], "no" if p["name"] in updates_off
                          else "yes") for p in plugins]
    lines += [
        "",
        "[web]",
        "# The web interface at http://<printer-ip> (port 80): mainsail or",
        "# fluidd. The other one is at http://<printer-ip>:81 while the Fluidd",
        "# plugin is installed. The WEB macro swaps them.",
        "port_80: %s" % web_port80,
        "",
        "[screen]",
        "# The touchscreen shows the log while a long install runs (DeltaKit",
        "# Moonraker, DeltaKit Klipper, the Updater's own install) and goes",
        "# back to normal when it's done: yes or no. T1 only.",
        "log: %s" % ("yes" if screen_log else "no"),
        "",
    ]
    for p in plugins:
        if p["kind"] == "web":
            lines += [
                "[%s]" % p["name"],
                "# Release channel for %s: stable or beta." % p["title"],
                "channel: %s" % channels[p["name"]],
                "",
            ]
    write_if_changed(selection_file(), "\n".join(lines))


@contextlib.contextmanager
def plugin_sudo():
    """Plugin installers run as pi and call sudo, and FLSun's image asks pi
    for a password. Allow it without one only while the installers run."""
    tmp = SUDOERS + ".tmp"
    with open(tmp, "w") as f:
        f.write("# DeltaKit Updater: removed when the plugin installers finish\n"
                "%s ALL=(ALL) NOPASSWD: ALL\n" % USER)
    os.chmod(tmp, 0o440)
    if subprocess.call(["visudo", "-cqf", tmp]) != 0:
        os.remove(tmp)
        raise RuntimeError("visudo rejected the temporary sudo rule")
    os.replace(tmp, SUDOERS)
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(SUDOERS)


def same_repo(a, b):
    def norm(url):
        return re.sub(r"(\.git)?/*$", "", url.strip()).lower()
    return norm(a) == norm(b)


def is_plugin_repo(url, p):
    """True if url is the plugin's origin or one of its former origins (a
    clone made before the repo was renamed on GitHub)."""
    return any(same_repo(url, u) for u in [p["repo"]] + p["former"])


# ------------------------------------------------------------ renamed repos
#
# GitHub forwards a renamed repo's old URL, so clones made before a rename
# keep working. But Moonraker's update manager and the Updater compare the
# clone's remote with the entry's origin, and treat a clone whose remote
# differs as someone else's repo. So once an entry names the new URL, every
# clone still on the old one is moved over, and so are update manager
# entries that installers copied into the config folder (those are never
# replaced on update).

# The Updater itself: its entry is in deltakit-updater.conf (flsun_updater.conf
# before the DeltaKit rename), which install.sh
# copies once, and the registry never lists it.
SELF_ORIGIN = "https://github.com/DIEHARDave/deltakit-updater.git"
SELF_FORMER_ORIGINS = ["https://github.com/DIEHARDave/FLSUN_Updater.git"]


def renamed_repos():
    """(name, path, origin, former origins) for the Updater and each git
    plugin whose registry entry lists flsun_former_origin."""
    out = [(n, REPO_DIR, SELF_ORIGIN, SELF_FORMER_ORIGINS) for n in SELF_NAMES]
    for p in load_registry():
        if p["kind"] == "git" and p["former"]:
            out.append((p["name"], p["abspath"], p["repo"], p["former"]))
    return [r for r in out if r[3]]


def move_clone(path, origin, former):
    """Points a clone's remote at origin if it is on a former URL. Returns
    True if it changed."""
    if not os.path.isdir(os.path.join(path, ".git")):
        return False
    current = user_output(["git", "remote", "get-url", "origin"], path)
    if current is None or same_repo(current, origin):
        return False
    if not any(same_repo(current, u) for u in former):
        return False  # someone else's fork: leave it alone
    if run_logged(["git", "remote", "set-url", "origin", origin],
                  cwd=path, as_user=True):
        log("%s moved to %s (was %s)" % (path, origin, current))
        return True
    return False


def move_copied_entry(name, origin, former):
    """Rewrites origin: in a [update_manager name] section (written or
    commented out) of a config file that isn't a link into a repo. Returns
    True if a file changed."""
    changed = False
    headers = (update_header_re(name), update_header_re(name, True))
    for path in sorted(glob.glob(os.path.join(CONFIG_DIR, "*.conf"))):
        if path in GENERATED_ALL or os.path.islink(path):
            continue  # a link follows its repo; GENERATED is rewritten anyway
        try:
            with open(path, errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            continue
        inside, dirty = False, False
        for i, line in enumerate(lines):
            if any(h.match(line) for h in headers):
                inside = True
                continue
            if re.match(r"^#?\[", line):
                inside = False
            m = re.match(r"^(#?\s*origin\s*[:=]\s*)(\S+)\s*$", line) if inside else None
            if m and any(same_repo(m.group(2), u) for u in former):
                lines[i] = m.group(1) + origin
                dirty = True
        if dirty:
            shutil.copy2(path, path + BACKUP_SUFFIX)
            with open(path, "w") as f:
                f.write("\n".join(lines))
            give_to_user(path)
            log("%s: [update_manager %s] now updates from %s"
                % (os.path.basename(path), name, origin))
            changed = True
    return changed


def linked_entry_origin(name):
    """origin: of the plugin's own [update_manager name] entry if that file
    is a link into its repo (it changes only when the plugin updates), else
    None."""
    own = own_update_file(name)
    if not own or not os.path.islink(own):
        return None
    with open(own, errors="replace") as f:
        lines = f.read().split("\n")
    block = update_block(lines, name, False) or update_block(lines, name, True)
    for line in lines[block[0]:block[1]] if block else []:
        m = re.match(r"^#?\s*origin\s*[:=]\s*(\S+)\s*$", line)
        if m:
            return m.group(1)
    return None


def fix_renamed_repos():
    changed = False
    for name, path, origin, former in renamed_repos():
        changed = move_copied_entry(name, origin, former) or changed
        linked = linked_entry_origin(name)
        if linked and any(same_repo(linked, u) for u in former):
            # Its own entry still names the old URL; moving the clone now
            # would make Moonraker flag it. Once the plugin's update brings
            # the new URL, Moonraker follows GitHub's redirect and moves the
            # clone itself (or the next run here does).
            continue
        changed = move_clone(path, origin, former) or changed
    if changed:
        # Moonraker read the old remotes and entries at its start.
        restart_service("moonraker")


# ---------------------------------------------- plugins renamed on the printer
#
# A registry entry can list the plugin's names and folders from before a
# rename (deltakit_former_name, deltakit_former_path). Each run moves what
# is still under an old name, without reinstalling anything:
#   - the folder is renamed, and a link is left at the old path, so
#     services, includes and scripts that name the old path keep working,
#   - the state file's entry is carried over,
#   - update manager entries that installers copied into the config folder
#     get the new name and path (one that is a link into the plugin's repo
#     changes when the plugin updates),
#   - choices, [updates] and channels under the old name are read as the
#     new name, and the choices file is written with the new one
#     (sync_plugins, apply_recovery).

def former_name_map(plugins):
    """{old name: new name} for the plugins renamed on the printer."""
    return {old: p["name"] for p in plugins for old in p["former_names"]}


def rename_keys(values, renamed):
    """values with old names replaced by new ones; a value already under the
    new name wins."""
    out = dict(values)
    for old, new in renamed.items():
        if old in out:
            value = out.pop(old)
            out.setdefault(new, value)
    return out


def move_folder(old, new):
    """Renames old to new and leaves a link at old. Returns True if it
    moved."""
    if os.path.islink(old) or not os.path.isdir(old):
        return False
    if os.path.lexists(new):
        log("%s and %s both exist; move one of them out of the way"
            % (old, new))
        return False
    os.rename(old, new)
    os.symlink(new, old)
    os.lchown(old, USER_PW.pw_uid, USER_PW.pw_gid)
    log("%s moved to %s (a link is left at the old path)" % (old, new))
    return True


def rename_copied_entry(old, p):
    """Renames [update_manager old] to the plugin's name, with its path:,
    in config files that aren't links into a repo. Returns True if a file
    changed."""
    changed = False
    headers = (update_header_re(old), update_header_re(old, True))
    taken = (update_header_re(p["name"]), update_header_re(p["name"], True))
    for path in sorted(glob.glob(os.path.join(CONFIG_DIR, "*.conf"))):
        if path in GENERATED_ALL or os.path.islink(path):
            continue
        try:
            with open(path, errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            continue
        if any(h.match(l) for l in lines for h in taken):
            continue  # already has the new name; leave the old one be
        inside, dirty = False, False
        for i, line in enumerate(lines):
            if any(h.match(line) for h in headers):
                lines[i] = line.replace(old, p["name"], 1)
                inside, dirty = True, True
                continue
            if re.match(r"^#?\[", line):
                inside = False
            m = re.match(r"^(#?\s*path\s*[:=]\s*)(\S+)\s*$", line) if inside else None
            if m and os.path.normpath(expand(m.group(2))) in p["former_paths"]:
                lines[i] = m.group(1) + p["path"]
        if dirty:
            shutil.copy2(path, path + BACKUP_SUFFIX)
            with open(path, "w") as f:
                f.write("\n".join(lines))
            give_to_user(path)
            log("%s: [update_manager %s] is now [update_manager %s]"
                % (os.path.basename(path), old, p["name"]))
            changed = True
    return changed


def fix_renamed_plugins():
    plugins = [p for p in load_registry()
               if p["former_names"] or p["former_paths"]]
    if not plugins:
        return
    if print_state() in ("printing", "paused"):
        log("A print is running; renamed plugins move after it")
        return
    state = load_state()
    state_changed = restart = False
    for p in plugins:
        for old in p["former_paths"]:
            if move_folder(old, p["abspath"]):
                restart = True
                if p["kind"] == "web":
                    # The previous release, kept for a rollback.
                    move_folder(old + ".old", p["abspath"] + ".old")
        for old in p["former_names"]:
            if old in state["installed"]:
                value = state["installed"].pop(old)
                state["installed"].setdefault(p["name"], value)
                state_changed = True
                log("%s is now %s" % (old, p["name"]))
            restart = rename_copied_entry(old, p) or restart
    if state_changed:
        save_state(state)
    if restart:
        # Moonraker read the old paths and entries at its start.
        restart_service("moonraker")


# ------------------------------------------------- the Updater's own rename
#
# Until version 0.11 the Updater was FLSUN_Updater: ~/FLSUN_Updater,
# flsun_updater.py, the flsun_updater services, [update_manager
# flsun_updater] in flsun_updater.conf, flsun_plugins.cfg, the Moonraker
# component [flsun_plugins], flsun_updater_macros.cfg and so on. Moonraker
# updates it in ~/FLSUN_Updater and restarts flsun_updater.service, whose
# flsun_updater.py now starts deltakit_updater.py. Each run then moves what
# is still under an old name; every move checks first, so a run cut short
# is finished by the next one:
#   - move_self, before the steps: the folder (a link is left at the old
#     path), then the run starts again from the new folder,
#   - rename_self, the first step: the Moonraker settings, the allowed
#     services, the plugin choices, the state file and the downloads,
#   - ensure_units: the services (the old names stay as aliases),
#   - sync_plugins: the update entries file and its include, the Moonraker
#     component and the plugin macros, then one Moonraker restart.

SELF_SERVICE = "deltakit-updater"
SELF_SERVICE_OLD = "flsun_updater"


def move_self():
    """Moves ~/FLSUN_Updater to ~/deltakit-updater, leaving a link at the
    old path. Returns True if it moved."""
    if REPO_DIR != SELF_OLD_DIR:
        return False
    return move_folder(SELF_OLD_DIR, SELF_DIR)


def self_conf_text(text):
    """flsun_updater.conf as deltakit-updater.conf: the section, its path
    and managed_services get the new names; settings changed by hand
    (channel, ...) stay."""
    out = []
    for line in text.split("\n"):
        line = re.sub(r"^(#?)\[update_manager\s+%s\]" % SELF_SERVICE_OLD,
                      r"\1[update_manager %s]" % SELF_SERVICE, line)
        line = re.sub(r"^(#?\s*path\s*[:=]\s*)(~|%s)/FLSUN_Updater/?\s*$"
                      % re.escape(HOME), r"\1~/deltakit-updater", line)
        line = re.sub(r"^(#?\s*managed_services\s*[:=].*)\b%s\b"
                      % SELF_SERVICE_OLD, r"\1" + SELF_SERVICE, line)
        if re.match(r"^#\s", line):  # comments, not commented-out options
            line = (line.replace("FLSUN_Updater", "DeltaKit Updater")
                    .replace("flsun_updater.conf", "deltakit-updater.conf")
                    .replace("flsun_plugins.cfg", "deltakit_plugins.cfg"))
        out.append(line)
    return "\n".join(out)


def move_config(old, new, conf, transform):
    """Moves the config file old, included from conf, to new: writes new
    from transform(old's text), renames the include, then removes old.
    Returns True if anything changed."""
    changed = False
    if os.path.isfile(old) and not os.path.lexists(new):
        with open(old, errors="replace") as f:
            write_if_changed(new, transform(f.read()))
        log("%s is now %s" % (os.path.basename(old), os.path.basename(new)))
        changed = True
    if os.path.lexists(new):
        changed = rename_include(conf, os.path.basename(old),
                                 os.path.basename(new)) or changed
        if os.path.isfile(old) and not os.path.islink(old):
            os.remove(old)
            changed = True
    return changed


def fix_asvc():
    """Moonraker may restart the Updater's service after updating it, if
    moonraker.asvc lists it. Returns True if the file changed."""
    if not os.path.isfile(ASVC):
        return False
    with open(ASVC) as f:
        lines = [l.strip() for l in f.read().splitlines()]
    new = [l for l in lines if l != SELF_SERVICE_OLD]
    if SELF_SERVICE not in new and (os.path.exists(SELF_CONF)
                                    or SELF_SERVICE_OLD in lines):
        new.append(SELF_SERVICE)
    if new == lines:
        return False
    write_if_changed(ASVC, "\n".join(new) + "\n")
    log("moonraker.asvc: Moonraker may restart %s" % SELF_SERVICE)
    return True


def rename_self():
    global _moonraker_restart
    if move_config(SELF_CONF_OLD, SELF_CONF, MOONRAKER_CONF, self_conf_text):
        _moonraker_restart = True
    if fix_asvc():
        _moonraker_restart = True
    # The plugin choices; the old file keeps a note pointing to the new one.
    if selection_file() == SELECTION_OLD:
        with open(SELECTION_OLD, errors="replace") as f:
            write_if_changed(SELECTION_NEW, f.read())
        write_if_changed(SELECTION_OLD, SELECTION_NOTE)
        log("The plugin choices moved from flsun_plugins.cfg to "
            "deltakit_plugins.cfg")
    if os.path.isfile(STATE_OLD):
        if os.path.exists(STATE):
            os.remove(STATE_OLD)
        else:
            os.rename(STATE_OLD, STATE)
    # Moonraker, until its restart, may still download into the old one.
    if (os.path.isdir(STAGING_OLD) and not os.path.islink(STAGING_OLD)
            and os.path.isdir(STAGING)):
        shutil.rmtree(STAGING_OLD)   # only leftover downloads
    else:
        move_folder(STAGING_OLD, STAGING)


# ---------------------------------------------------- plugins from our repos

def run_plugin_script(p, key):
    """Runs the repo's install or uninstall script, if it has one. Plugins
    that only need to be cloned have none, as in Zmod."""
    script = p.get(key)
    if not script or script == "none":
        return True
    path = os.path.join(p["abspath"], script)
    if not os.path.isfile(path):
        return True
    log("  running %s" % script)
    cmd = [path] if os.access(path, os.X_OK) else ["bash", path]
    with plugin_sudo():
        return run_logged(cmd, cwd=p["abspath"], as_user=True)


def install_git_plugin(p, state):
    path = p["abspath"]
    if not os.path.exists(path):
        if not run_logged(["git", "clone", "--branch", p["branch"], "--",
                           p["repo"], path], cwd=HOME, as_user=True):
            log("  could not download %s" % p["repo"])
            return False
        if p["channel"] == "stable":
            # Start on the newest release tag, as Moonraker's stable channel
            # would, not on untested commits at the branch head.
            tag = user_output(["git", "describe", "--tags", "--abbrev=0",
                               "--match", "v[0-9]*"], path)
            if tag and run_logged(["git", "reset", "-q", "--hard", tag],
                                  cwd=path, as_user=True):
                log("  on release %s" % tag)
    else:
        origin = user_output(["git", "remote", "get-url", "origin"], path)
        if origin is None or not is_plugin_repo(origin, p):
            log("  %s exists but is not a copy of %s; move it out of the way"
                % (path, p["repo"]))
            return False
    return run_plugin_script(p, "install")


def remove_git_plugin(p):
    if os.path.isdir(p["abspath"]):
        if not run_plugin_script(p, "uninstall"):
            return False
        shutil.rmtree(p["abspath"])
    return True


# ------------------------------------------- plugins from others' releases

def load_hook(p):
    if not p.get("hook"):
        return None
    spec = importlib.util.spec_from_file_location(
        "deltakit_hook_" + p["hook"], os.path.join(HOOKS_DIR, p["hook"] + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def call_hook(p, func, *args):
    module = load_hook(p)
    if module is not None and hasattr(module, func):
        getattr(module, func)(p, *(args + (log,)))


def find_release(p, channel):
    """Returns (tag, download url) of the newest release on the channel
    that has the plugin's asset and that its hook accepts, or None."""
    accepts = getattr(load_hook(p), "accepts_release", None)
    req = urllib.request.Request(
        "https://api.github.com/repos/%s/releases?per_page=30" % p["repo"],
        headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        releases = json.loads(resp.read().decode())
    for rel in releases:
        if rel.get("draft") or (rel.get("prerelease") and channel == "stable"):
            continue
        for asset in rel.get("assets", []):
            if asset.get("name") == p["asset_name"]:
                if accepts and not accepts(p, rel["tag_name"], log):
                    break
                return rel["tag_name"], asset["browser_download_url"]
    return None


def ensure_staging():
    os.makedirs(STAGING, exist_ok=True)
    give_to_user(STAGING)


def copy_item(src, dst):
    if os.path.isdir(src) and not os.path.islink(src):
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst, follow_symlinks=False)


def remove_item(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def extract_zip(zip_path, dest):
    """Like zipfile's extractall, but keeps the files' permissions."""
    real_dest = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            target = os.path.realpath(os.path.join(dest, info.filename))
            if not target.startswith(real_dest + os.sep):
                raise RuntimeError("unsafe path in the release: "
                                   + info.filename)
            zf.extract(info, dest)
            mode = (info.external_attr >> 16) & 0o777
            if mode and not info.is_dir():
                os.chmod(target, mode)


def apply_release(p, zip_path):
    """Installs a release zip into the plugin's folder, keeping its
    persistent files and the previous version in <path>.old."""
    root = p["abspath"]
    new, old = root + ".new", root + ".old"
    remove_item(new)
    os.makedirs(new)
    try:
        extract_zip(zip_path, new)
        info = release_info(new)
        if info is None:
            raise RuntimeError("the release has no release_info.json")
        log("Installing %s %s" % (p["title"], info.get("version", "?")))
        if os.path.isdir(root):
            for pf in p["persistent_files"]:
                src = os.path.join(root, pf)
                if os.path.lexists(src):
                    dst = os.path.join(new, pf)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    remove_item(dst)
                    copy_item(src, dst)
        call_hook(p, "post_extract", root, new)
        if p["owner"] == "root":
            run(["chown", "-R", "root:root", new])
            run(["chmod", "-R", "go-w", new])
        else:
            run(["chown", "-R", "%s:%s" % (USER, USER), new])
    except Exception:
        remove_item(new)
        raise
    remove_item(old)
    if os.path.exists(root):
        os.rename(root, old)
    os.rename(new, root)
    call_hook(p, "after_install")


def install_web_plugin(p, state, channel):
    if is_installed(p, state):
        # Adopt an install made by hand from the same project's release.
        log("  found %s %s in %s" % (
            p["title"], (release_info(p["abspath"]) or {}).get("version", "?"),
            p["abspath"]))
        call_hook(p, "at_boot")
        return True
    if os.path.exists(p["abspath"]):
        log("  %s exists but is not %s; move it out of the way"
            % (p["abspath"], p["title"]))
        return False
    try:
        found = find_release(p, channel)
    except (OSError, ValueError) as e:
        log("  could not check %s's releases: %s" % (p["repo"], e))
        return False
    if found is None:
        log("  %s has no %s release with %s yet"
            % (p["repo"], channel, p["asset_name"]))
        return False
    tag, url = found
    ensure_staging()
    zip_path = os.path.join(STAGING, p["name"] + ".zip")
    log("  downloading %s %s" % (p["title"], tag))
    try:
        run(["curl", "-fsSL", "--retry", "3", "-o", zip_path, url])
        apply_release(p, zip_path)
    except RuntimeError as e:
        log("  %s" % e)
        return False
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(zip_path)
    return True


def remove_web_plugin(p):
    call_hook(p, "before_remove")
    for path in (p["abspath"], p["abspath"] + ".new", p["abspath"] + ".old"):
        remove_item(path)
    return True


# ---------------------------------------------------------------- the sync

def install_plugin(p, state, channel):
    log("Installing %s" % p["title"])
    with watch_conf(p, state):
        if p["kind"] == "web":
            ok = install_web_plugin(p, state, channel)
        else:
            ok = install_git_plugin(p, state)
    if not ok:
        state.setdefault("failed", {})[p["name"]] = {"at": int(time.time())}
        save_state(state)
        log("  %s was not installed; it will be tried again at the next "
            "run" % p["title"])
        return
    state.setdefault("failed", {}).pop(p["name"], None)
    state["installed"][p["name"]] = {"installed_at": int(time.time())}
    save_state(state)
    log("  %s installed" % p["title"])


def remove_plugin(p, state):
    log("Removing %s" % p["title"])
    with watch_conf(p, state):
        ok = (remove_web_plugin(p) if p["kind"] == "web"
              else remove_git_plugin(p))
    if not ok:
        log("  %s's uninstaller failed; leaving it in place" % p["title"])
        return
    state["installed"].pop(p["name"], None)
    save_state(state)
    log("  %s removed" % p["title"])


def render_section(name, options):
    lines = ["[update_manager %s]" % name]
    for key, value in options:
        if "\n" in value.strip():
            lines.append("%s:" % key)
            lines += ["    " + v.strip() for v in value.strip().splitlines()]
        else:
            lines.append("%s: %s" % (key, value.strip()))
    return "\n".join(lines) + "\n"


def write_update_entries(plugins, state, channels, updates_off=()):
    """Copies the entries of installed plugins into
    deltakit-updater-plugins.conf, leaving out those whose updates are off.
    Returns True if Moonraker needs a restart to see the change."""
    blocks, services, web = [], [], []
    own_changed = False
    for p in plugins:
        if not is_installed(p, state):
            continue
        own_name, own = p["name"], own_update_file(p["name"])
        for old in p["former_names"]:
            if own:
                break
            # A plugin's own entry, linked from its repo, keeps the old
            # name until the plugin updates.
            own_name, own = old, own_update_file(old)
        if own:
            # e.g. our DeltaKit plugins' installers add their own entry;
            # updates: no comments it out there.
            own_changed = set_own_entry(
                own, own_name, p["name"] not in updates_off) or own_changed
            continue
        if p["name"] in updates_off or p["self_updates"]:
            continue
        options = list(p["moonraker"])
        if p["kind"] == "web":
            options = [(k, channels[p["name"]] if k == "channel" else v)
                       for k, v in options]
            if not any(k == "channel" for k, _ in options):
                options.insert(1, ("channel", channels[p["name"]]))
            web.append(p["name"])
        else:
            opts = dict(options)
            svcs = opts.get("managed_services", "")
            is_service = opts.get("is_system_service", "true").lower()
            if p["name"] in svcs.split() or (
                    not svcs and is_service in ("true", "yes", "1")):
                services.append(p["name"])
        blocks.append(render_section(p["name"], options))
    # The component behind the plugin macros, which also makes type: web
    # entries work on FLSun's Moonraker.
    blocks.append("[%s]\n%s" % (
        COMPONENT_SECTION,
        "web_clients: %s\n" % " ".join(web) if web else ""))
    entries = "\n".join(blocks)
    try:
        with open(GENERATED) as f:
            old_entries = re.sub(r"^#.*\n|^\n", "", f.read(), flags=re.M)
    except FileNotFoundError:
        old_entries = None
    write_if_changed(GENERATED,
                     "# Written by the DeltaKit Updater on every run; don't edit. "
                     "Update\n# manager entries for the plugins it installs."
                     "\n\n" + entries)
    changed = (old_entries != re.sub(r"^\n", "", entries, flags=re.M)
               or own_changed)
    if services and os.path.exists(ASVC):
        with open(ASVC) as f:
            current = f.read()
        missing = [s for s in services if s not in current.split()]
        if missing:
            with open(ASVC, "a") as f:
                if current and not current.endswith("\n"):
                    f.write("\n")
                f.write("".join(s + "\n" for s in missing))
            changed = True
    return changed


INCLUDE_RE = r"^(\s*)\[include\s+%s\](.*)$"


def rename_include(path, old, new):
    """Makes [include old] lines in path [include new]; an [include old]
    next to an [include new] is removed instead. Returns True if the file
    changed."""
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        return False
    old_re = re.compile(INCLUDE_RE % re.escape(old), re.M)
    if not old_re.search(text):
        return False
    if re.search(INCLUDE_RE % re.escape(new), text, re.M):
        fixed = re.sub(INCLUDE_RE % re.escape(old) + r"\n?", "", text,
                       flags=re.M)
    else:
        fixed = old_re.sub(lambda m: "%s[include %s]%s"
                           % (m.group(1), new, m.group(2)), text)
    shutil.copy2(path, path + BACKUP_SUFFIX)
    with open(path, "w") as f:
        f.write(fixed)
    give_to_user(path)
    log("%s: [include %s] is now [include %s]"
        % (os.path.basename(path), old, new))
    return True


def included_anywhere(name):
    """True if a .cfg file in the config folder includes name."""
    pattern = re.compile(INCLUDE_RE % re.escape(name), re.M)
    for path in glob.glob(os.path.join(CONFIG_DIR, "*.cfg")):
        try:
            with open(path, errors="replace") as f:
                if pattern.search(f.read()):
                    return True
        except OSError:
            pass
    return False


def ensure_include():
    """Returns True if the include had to be added."""
    name = os.path.basename(GENERATED)
    include = "[include %s]" % name
    # Its name before the DeltaKit rename; write_update_entries has written
    # the new file by now.
    changed = rename_include(MOONRAKER_CONF, os.path.basename(GENERATED_OLD),
                             name)
    if os.path.isfile(GENERATED_OLD):
        os.remove(GENERATED_OLD)
        log("Removed %s (now %s)" % (os.path.basename(GENERATED_OLD), name))
    with open(MOONRAKER_CONF) as f:
        text = f.read()
    if any(line.strip() == include for line in text.splitlines()):
        return changed
    shutil.copy2(MOONRAKER_CONF, MOONRAKER_CONF + BACKUP_SUFFIX)
    write_if_changed(MOONRAKER_CONF, add_include(text, include))
    return True


# ------------------------------------------------ the owner's own settings
#
# moonraker.conf holds what FLSun shipped, what DeltaKit adds, and the
# [include] lines plugin installers append. Everything else (Spoolman, extra
# CORS domains, update entries added by hand) goes in user.moonraker.conf,
# which nothing but its owner writes. Moonraker reads an [include] where it
# stands, a later option overrides an earlier one, and a section may repeat
# across files, so the user file is included last. Moonraker (FLSun's 2023
# one too) stops at an [include] that matches no file, so the file is always
# created first.

ANY = None  # any value: FLSun's or DeltaKit's, not the owner's
_T1_TRUSTED = ("10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16",
               "172.16.0.0/12", "192.168.0.0/16", "FE80::/10", "::1/128")
_T1_CORS = ("*.lan", "*.local", "*://localhost", "*://localhost:*",
            "*://my.mainsail.xyz", "*://app.fluidd.xyz")
_V400_TRUSTED = ("100.0.0.0/8",) + _T1_TRUSTED
_V400_CORS = ("http://*.lan", "http://*.local", "https://my.mainsail.xyz",
              "http://my.mainsail.xyz", "https://app.fluidd.xyz",
              "http://app.fluidd.xyz")
# The sections FLSun ships in moonraker.conf (T1 family, and the V400's older
# file) plus the ones DeltaKit Moonraker adds. Per option: ANY, or the values
# FLSun ships, the first one being the T1 family's and the last the V400's.
# An option not listed, or with another value, is the owner's.
CORE_SECTIONS = {
    "server": {"host": ANY, "port": ANY, "klippy_uds_address": ANY,
               "enable_debug_logging": ANY},
    "authorization": {"trusted_clients": (_T1_TRUSTED, _V400_TRUSTED),
                      "cors_domains": (_T1_CORS, _V400_CORS)},
    "octoprint_compat": {},
    "history": {},
    "update_manager": {"channel": (("dev",),), "refresh_interval": ANY},
    "update_manager mainsail": ANY,
    "update_manager fluidd": ANY,
    "update_manager KlipperScreen": ANY,
    "database": ANY,
    "file_manager": ANY,
    "machine": ANY,
    "timelapse": ANY,
}
# Sections that plugin installers write into moonraker.conf: left where they
# are, so their uninstallers find them and their installers don't add them
# again. watch_conf records the ones an installer the Updater runs adds
# (state "conf_owners"); these are the ones written where it can't see, by
# installs from before it recorded them or by updates Moonraker pulls.
INSTALLER_SECTIONS = ("pushraker", "helix_print", "update_manager helixscreen",
                      "update_manager afc-software")
USER_CONF_HEADER = """\
# Your own Moonraker settings: Spoolman, extra CORS domains, update entries
# you add, and anything else DeltaKit and FLSun don't ship.
#
# moonraker.conf includes this file on its last line, so what you set here
# wins over moonraker.conf and the plugins' files. A section may also be in
# moonraker.conf: name only the options you change. A list option (such as
# cors_domains) replaces the whole list, so give all of its lines.
#
# Updates and plugin installs never change this file. The DeltaKit Updater
# moved the settings you had added to moonraker.conf here.
"""
SECTION_RE = re.compile(r"^\s*\[([^]]+)\]")
INLINE_COMMENT_RE = re.compile(r" +[#;]")


def parse_conf(text):
    """Moonraker's reading of a config file, line by line. Returns the
    lines and a list of items in file order:
      {"kind": "include", "name": path, "start": i, "end": i + 1}
      {"kind": "section", "name": name, "start": i (attached comments
       included), "header": i, "end": after its last option line,
       "options": {option: (start, end)}}
    Comment and blank lines after a section's last option are left out of
    it."""
    lines = text.splitlines(True)
    items = []
    cur = None
    opt = None
    opt_indent = -1
    for i, raw in enumerate(lines):
        if not raw.strip() or raw.lstrip()[0] in "#;":
            continue
        line = raw.rstrip("\r\n").expandtabs(4)
        m = INLINE_COMMENT_RE.search(line)
        if m:
            line = line[:m.start()]
        indent = len(line) - len(line.lstrip())
        if opt is not None and opt_indent != -1 and indent > opt_indent:
            cur["options"][opt] = (cur["options"][opt][0], i + 1)
            cur["end"] = i + 1
            continue
        m = SECTION_RE.match(line)
        if m:
            opt = None
            opt_indent = -1
            name = m.group(1).strip()
            start = i
            while start > 0 and lines[start - 1].strip() \
                    and lines[start - 1].lstrip()[0] in "#;":
                start -= 1
            if items and start < items[-1]["end"]:
                start = i
            if name.startswith("include "):
                items.append({"kind": "include", "name": name[8:].strip(),
                              "start": i, "header": i, "end": i + 1})
                cur = None
            else:
                cur = {"kind": "section", "name": name, "start": start,
                       "header": i, "end": i + 1, "options": {}}
                items.append(cur)
            continue
        if cur is None:
            continue
        opt_indent = indent
        opt = re.split(r"[:=]", line, maxsplit=1)[0].strip()
        cur["options"][opt] = (i, i + 1)
        cur["end"] = i + 1
    return lines, items


def option_value(lines, span):
    """An option's value as a tuple of its non-empty lines."""
    first = INLINE_COMMENT_RE.split(lines[span[0]].rstrip("\r\n"))[0]
    first = (re.split(r"[:=]", first, maxsplit=1)[1]
             if re.search(r"[:=]", first) else "")
    values = [first.strip()]
    for raw in lines[span[0] + 1:span[1]]:
        if raw.strip() and raw.lstrip()[0] not in "#;":
            values.append(INLINE_COMMENT_RE.split(raw.strip())[0].strip())
    return tuple(v for v in values if v)


def render_option(name, value):
    if len(value) == 1:
        return "%s: %s\n" % (name, value[0])
    return "%s:\n%s" % (name, "".join("    %s\n" % v for v in value))


def included_options(path, seen=None):
    """(section, option) pairs that path and its includes set."""
    seen = set() if seen is None else seen
    real = os.path.realpath(path)
    if real in seen:
        return set()
    seen.add(real)
    try:
        with open(path, errors="replace") as f:
            lines, items = parse_conf(f.read())
    except OSError:
        return set()
    found = set()
    for item in items:
        if item["kind"] == "include":
            for p in include_paths(path, item["name"]):
                found |= included_options(p, seen)
        else:
            found |= {(item["name"], o) for o in item["options"]}
    return found


def include_paths(conf, name):
    base = os.path.dirname(conf)
    pattern = name if name.startswith("/") else os.path.join(base, name)
    return sorted(glob.glob(pattern))


def is_user_include(item):
    return (item["kind"] == "include"
            and item["name"] == os.path.basename(USER_CONF))


def add_include(text, include):
    """text with the include line added: above the user file's include, so
    that one stays last, else at the end."""
    user = "[include %s]" % os.path.basename(USER_CONF)
    lines = text.splitlines(True)
    for i, line in enumerate(lines):
        if line.strip() == user:
            return "".join(lines[:i]) + include + "\n\n" + "".join(lines[i:])
    return "%s%s\n%s\n" % (text, "" if text.endswith("\n") or not text
                           else "\n", include)


def default_value(section, option):
    """The value FLSun ships for this printer, or None."""
    spec = CORE_SECTIONS.get(section)
    if not isinstance(spec, dict):
        return None
    values = spec.get(option)
    if not values:
        return None
    return values[-1] if os.path.isfile(LEGACY_MARKER) else values[0]


def conf_sections(path=None):
    """The section names in moonraker.conf (not its includes)."""
    try:
        with open(path or MOONRAKER_CONF, errors="replace") as f:
            _lines, items = parse_conf(f.read())
    except OSError:
        return set()
    return {it["name"] for it in items if it["kind"] == "section"}


@contextlib.contextmanager
def watch_conf(p, state):
    """Records the sections that a plugin's installer, uninstaller or hook
    adds to moonraker.conf as that plugin's (state "conf_owners")."""
    before = conf_sections()
    try:
        yield
    finally:
        added = conf_sections() - before
        if added:
            owners = state.setdefault("conf_owners", {})
            for name in sorted(added):
                owners[name] = p["name"]
                log("  [%s] in moonraker.conf is %s's" % (name, p["name"]))
            save_state(state)


def installer_sections(state=None):
    """Sections left in moonraker.conf for the plugins' installers."""
    state = load_state() if state is None else state
    return set(INSTALLER_SECTIONS) | set(state.get("conf_owners", {}))


def is_core(section, option, value, owned=()):
    if section in INSTALLER_SECTIONS or section in owned:
        return True
    if section not in CORE_SECTIONS:
        return False
    spec = CORE_SECTIONS[section]
    if spec is ANY:
        return True
    if option not in spec:
        return False
    return spec[option] is ANY or value in spec[option]


def split_user_settings(core_text, user_text, core_path, owned=()):
    """Moves the owner's settings from moonraker.conf to the user file.
    Returns (core_text, user_text, moved): moved lists "[section] option"
    strings. What Moonraker ends up with is unchanged:
      - an option that a later include sets anyway is left alone (it never
        counted);
      - an option already in the user file keeps the user file's value, unless
        moonraker.conf set it below the user file's include (then that one
        counted, and replaces it);
      - an option FLSun ships with another value goes back to FLSun's value,
        the owner's going to the user file, which is read after it."""
    lines, items = parse_conf(core_text)
    # Without the include, the user file's settings never counted.
    user_at = next((i for i, it in enumerate(items) if is_user_include(it)),
                   -1)
    moves = []        # (section, option, value lines, override)
    whole = []        # (section, block text, override)
    drop = set()      # line numbers removed from moonraker.conf
    replace = {}      # line number -> replacement text
    for n, item in enumerate(items):
        if item["kind"] != "section":
            continue
        name = item["name"]
        later = set()
        for it in items[n + 1:]:
            if it["kind"] == "include" and not is_user_include(it):
                for p in include_paths(core_path, it["name"]):
                    later |= included_options(p)
        override = n > user_at
        user_opts = []
        for opt, span in item["options"].items():
            value = option_value(lines, span)
            if is_core(name, opt, value, owned) or (name, opt) in later:
                continue
            user_opts.append((opt, span))
        core_section = (name in CORE_SECTIONS or name in INSTALLER_SECTIONS
                        or name in owned)
        if not user_opts and (core_section or item["options"]):
            continue
        if not core_section and len(user_opts) == len(item["options"]):
            block = "".join(lines[item["start"]:item["end"]])
            whole.append((name, block, item["options"].keys(), override))
            drop.update(range(item["start"], item["end"]))
            continue
        for opt, span in user_opts:
            moves.append((name, opt, "".join(lines[span[0]:span[1]]),
                          override))
            drop.update(range(span[0], span[1]))
            default = default_value(name, opt)
            if default:
                replace[span[0]] = render_option(opt, default)
    if not moves and not whole:
        return core_text, user_text, []
    out = []
    for i, line in enumerate(lines):
        if i in replace:
            out.append(replace[i])
        elif i not in drop:
            out.append(line)
    core_new = re.sub(r"\n{3,}", "\n\n", "".join(out))
    user_new = user_text
    moved = []
    for name, block, opts, override in whole:
        user_new, done = merge_section(user_new, name, block, override)
        moved.extend("[%s] %s" % (name, o) for o in opts if o in done)
        if not opts:
            moved.append("[%s] (no options)" % name)
    for name, opt, text, override in moves:
        block = "[%s]\n%s" % (name, text)
        user_new, done = merge_section(user_new, name, block, override)
        moved.extend("[%s] %s" % (name, o) for o in done)
    return core_new, user_new, moved


def merge_section(user_text, name, block, override):
    """Adds a section's block to the user file. If the user file has the
    section already, each option is added to it, or (override) replaces the
    user file's. Returns (text, options written)."""
    blines, bitems = parse_conf(block)
    section = next(it for it in bitems if it["kind"] == "section")
    ulines, uitems = parse_conf(user_text)
    target = next((it for it in uitems if it["kind"] == "section"
                   and it["name"] == name), None)
    if target is None:
        text = user_text
        if text and not text.endswith("\n"):
            text += "\n"
        if text:
            text += "\n"
        return text + block.rstrip("\n") + "\n", list(section["options"])
    written = []
    insert = []
    replace = {}
    for opt, span in section["options"].items():
        opt_text = "".join(blines[span[0]:span[1]])
        if opt in target["options"]:
            if override:
                replace[target["options"][opt]] = opt_text
                written.append(opt)
            continue
        insert.append(opt_text)
        written.append(opt)
    out = []
    for i, line in enumerate(ulines):
        span = next((s for s in replace if s[0] == i), None)
        if span is not None:
            out.append(replace[span])
        elif any(s[0] < i < s[1] for s in replace):
            pass
        else:
            out.append(line)
        if i == target["end"] - 1:
            if not line.endswith("\n"):
                out[-1] += "\n"
            out.extend(insert)
    return "".join(out), written


def keep_user_include_last(text):
    """text with [include user.moonraker.conf] after every other section
    and include. Returns (text, changed)."""
    include = "[include %s]" % os.path.basename(USER_CONF)
    lines, items = parse_conf(text)
    at = [i for i, it in enumerate(items) if is_user_include(it)]
    if at and at[0] == len(items) - 1 and len(at) == 1:
        return text, False
    kept = [line for line in lines if line.strip() != include]
    body = "".join(kept).rstrip("\n")
    return "%s\n\n%s\n" % (body, include) if body else include + "\n", True


def fix_user_conf():
    global _moonraker_restart
    if ensure_user_conf():
        _moonraker_restart = True


def ensure_user_conf():
    """Creates user.moonraker.conf, keeps its include last in moonraker.conf
    and moves the owner's settings there. Returns True if Moonraker's config
    changed (it needs a restart)."""
    if not os.path.isfile(MOONRAKER_CONF):
        return False
    with open(MOONRAKER_CONF) as f:
        core = f.read()
    if not os.path.isfile(USER_CONF):
        write_if_changed(USER_CONF, USER_CONF_HEADER)
        log("Created %s for your own Moonraker settings"
            % os.path.basename(USER_CONF))
    with open(USER_CONF) as f:
        user = f.read()
    state = load_state()
    owners = state.get("conf_owners", {})
    # An uninstaller took its section away: forget it.
    present = conf_sections()
    gone = [name for name in owners if name not in present]
    if gone:
        for name in gone:
            owners.pop(name)
        save_state(state)
    # Split first: where the include stood decides which value counted.
    new_core, new_user, moved = split_user_settings(
        core, user, MOONRAKER_CONF, installer_sections(state))
    new_core, changed = keep_user_include_last(new_core)
    if new_core == core and new_user == user:
        return False
    if print_state() in ("printing", "paused"):
        log("A print is running; your Moonraker settings move after it")
        return False
    if not os.path.exists(USER_CONF_BACKUP):
        shutil.copy2(MOONRAKER_CONF, USER_CONF_BACKUP)
        give_to_user(USER_CONF_BACKUP)
    shutil.copy2(MOONRAKER_CONF, MOONRAKER_CONF + BACKUP_SUFFIX)
    # The user file first: a power cut in between leaves a setting in both
    # files (the same value twice), never in neither.
    write_if_changed(USER_CONF, new_user)
    write_if_changed(MOONRAKER_CONF, new_core)
    sections = {}
    for m in moved:
        sect, opt = m[1:].split("] ", 1)
        sections.setdefault(sect, []).append(opt)
    for sect, opts in sections.items():
        log("Moved [%s] %s from moonraker.conf to %s"
            % (sect, ", ".join(opts), os.path.basename(USER_CONF)))
    if changed:
        log("[include %s] is the last line of moonraker.conf"
            % os.path.basename(USER_CONF))
    return True


def file_mentions(path, text):
    try:
        with open(path, errors="replace") as f:
            return text in f.read()
    except OSError:
        return False


def add_klipper_includes(text, includes):
    """text with the lines added, above SAVE_CONFIG's block, which must stay
    last."""
    block = "\n".join(includes) + "\n"
    if SAVE_CONFIG_MARK in text:
        head, tail = text.split(SAVE_CONFIG_MARK, 1)
        return "%s\n\n%s\n%s%s" % (head.rstrip("\n"), block,
                                   SAVE_CONFIG_MARK, tail)
    return text + ("" if text.endswith("\n") or not text else "\n") + block


def take_klipper_includes(text, names):
    """(text without the [include] lines of names, those lines). Only the
    config part: SAVE_CONFIG's block is left as it is."""
    head, mark, tail = text.partition(SAVE_CONFIG_MARK)
    patterns = [re.compile(INCLUDE_RE % re.escape(n)) for n in names]
    kept, taken = [], []
    for line in head.splitlines(True):
        bare = line.rstrip("\n")
        # An indented line belongs to the option above it.
        if not line[:1].isspace() and any(p.match(bare) for p in patterns):
            taken.append(bare)
        else:
            kept.append(line)
    return "".join(kept) + mark + tail, taken


def ensure_plugin_includes():
    """Moves plugins' [include] lines from printer.cfg to PLUGIN_INCLUDES
    while DeltaKit Klipper runs upstream Klipper, and back once DeltaKit
    Klipper is gone. Returns True if Klipper has to restart: not after a move
    there, since upstream Klipper gets the same includes either way."""
    if not os.path.isfile(PRINTER_CFG):
        return False
    exists = os.path.isfile(PLUGIN_INCLUDES)
    known = file_mentions(KLIPPER_CFG_SCRIPT, os.path.basename(PLUGIN_INCLUDES))
    if known and not exists and not os.path.exists(FLSUN_KLIPPER_DROPIN):
        return False    # FLSun's Klipper runs, and reads printer.cfg
    if not known and not exists:
        return False
    with open(PRINTER_CFG) as f:
        stock = f.read()
    if not known:
        # Nothing reads the file any more.
        if print_state() in ("printing", "paused"):
            log("A print is running; the plugins' includes move after it")
            return False
        with open(PLUGIN_INCLUDES) as f:
            lines = [line.rstrip("\n") for line in f
                     if line.startswith("[include ")]
        have = set(line.strip() for line in stock.splitlines())
        lines = [line for line in lines if line.strip() not in have]
        if lines:
            shutil.copy2(PRINTER_CFG, PRINTER_CFG + BACKUP_SUFFIX)
            write_if_changed(PRINTER_CFG, add_klipper_includes(stock, lines))
        os.remove(PLUGIN_INCLUDES)
        log("DeltaKit Klipper is gone: the plugins' includes are back in "
            "printer.cfg")
        return bool(lines)

    names = [n for n in PLUGIN_INCLUDE_NAMES
             if not n.startswith("pushraker.")
             or all(file_mentions(sync, os.path.basename(PLUGIN_INCLUDES))
                    for sync in PUSHRAKER_SYNCS if os.path.exists(sync))]
    new_stock, taken = take_klipper_includes(stock, names)
    if exists and not taken:
        return False
    if print_state() in ("printing", "paused"):
        log("A print is running; the plugins' includes move after it")
        return False
    if exists:
        with open(PLUGIN_INCLUDES) as f:
            text = f.read()
    else:
        text = PLUGIN_INCLUDES_HEADER
    have = set(line.strip() for line in text.splitlines())
    new = [line for line in taken if line.strip() not in have]
    if taken and not os.path.exists(PLUGIN_INCLUDES_BACKUP):
        shutil.copy2(PRINTER_CFG, PLUGIN_INCLUDES_BACKUP)
        give_to_user(PLUGIN_INCLUDES_BACKUP)
    # The new file first, and on the disk: a power cut in between leaves a
    # line in both files (it counts once), never in neither.
    write_if_changed(PLUGIN_INCLUDES,
                     add_klipper_includes(text, new) if new else text)
    if taken:
        fd = os.open(PLUGIN_INCLUDES, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        write_if_changed(PRINTER_CFG, new_stock)
        log("Moved %s from printer.cfg to %s"
            % (", ".join(taken), os.path.basename(PLUGIN_INCLUDES)))
    return False


def ensure_macros():
    """Links the plugin macros into Klipper's config and includes them from
    PLUGIN_INCLUDES where it is used, else from printer.cfg. Returns True if
    Klipper needs a restart to load them."""
    printer_cfg = PLUGIN_INCLUDES if os.path.isfile(PLUGIN_INCLUDES) \
        else PRINTER_CFG
    changed = False
    if os.path.realpath(MACROS_LINK) != MACROS_SRC:
        replace_link(MACROS_SRC, MACROS_LINK)
        changed = True
    # The name before the DeltaKit rename. Its link stays while a file
    # still includes it: DeltaKit Klipper copies printer.cfg's includes
    # into its own file only when Klipper starts, and a missing file would
    # stop Klipper at a RESTART. The old file in the repo is empty now.
    old = os.path.basename(MACROS_LINK_OLD)
    changed = rename_include(printer_cfg, old, os.path.basename(MACROS_LINK)) \
        or changed
    if os.path.islink(MACROS_LINK_OLD) and not included_anywhere(old):
        os.remove(MACROS_LINK_OLD)
        log("Removed %s (now %s)" % (old, os.path.basename(MACROS_LINK)))
    include = "[include %s]" % os.path.basename(MACROS_LINK)
    with open(printer_cfg) as f:
        text = f.read()
    if not any(line.strip() == include for line in text.splitlines()):
        shutil.copy2(printer_cfg, printer_cfg + BACKUP_SUFFIX)
        write_if_changed(printer_cfg, add_klipper_includes(text, [include]))
        log("Added the plugin macros to %s" % os.path.basename(printer_cfg))
        changed = True
    if printer_cfg == PLUGIN_INCLUDES \
            and not os.path.exists(FLSUN_KLIPPER_DROPIN):
        # Switched back to FLSun's Klipper, which doesn't read the file: a
        # restart wouldn't load them.
        return False
    return changed or macros_missing()


def macros_missing():
    """True if Klipper runs without a macro the macros file defines: an
    update added one, and the file is a link, so nothing else changed.
    False when Klipper can't be asked."""
    with open(MACROS_SRC) as f:
        wanted = set(m.lower() for m in re.findall(
            r"^\[gcode_macro\s+(\S+)\]", f.read(), re.M))
    deadline = time.time() + 60
    while True:
        try:
            loaded = moonraker("GET", "/printer/objects/list")["objects"]
            break
        except (OSError, ValueError, KeyError):
            # Klipper not ready yet, or Moonraker restarting.
            if time.time() > deadline:
                return False
            time.sleep(5)
    have = set(o.split(None, 1)[1].lower() for o in loaded
               if o.startswith("gcode_macro "))
    missing = sorted(wanted - have)
    if missing:
        log("Klipper hasn't loaded the new plugin macros yet: "
            + ", ".join(m.upper() for m in missing))
    return bool(missing)


# ------------------------------------------------- install log on the screen

def _screen_hook(plugins):
    """The HelixScreen hook's functions that stop and start the T1's screen,
    FLSun's or HelixScreen, and the HelixScreen folder they look for."""
    helix = next((p for p in plugins if p["hook"] == "helixscreen"), None)
    if helix is None:
        return None, None
    return load_hook(helix), helix["abspath"]


def screen_log_shown(title, plugins=None):
    """Puts the log on the touchscreen until screen_log_hidden. Only on the
    T1, whose screen the HelixScreen hook knows how to stop and start, and
    not where FLSun's monitor would start its screen again over the log.
    Returns True if it is shown."""
    global _screen
    if _screen is not None or not read_screen_log():
        return False
    if printer_model() != "t1" or not os.path.exists("/dev/fb0"):
        return False
    if subprocess.call(["systemctl", "is-active", "--quiet",
                        "monitor.service"]) == 0:
        return False
    try:
        import screen_log
        hook, helix_dir = _screen_hook(plugins or load_registry())
    except Exception as e:
        log("Install log not shown on the screen: %s" % e)
        return False
    if hook is None:
        return False
    screen = screen_log.ScreenLog(
        "DeltaKit Updater: %s - don't turn the printer off" % title, log,
        lambda: hook._stop_screen(helix_dir),
        lambda: hook._start_screen(log))
    if not screen.start():
        return False
    _screen = screen
    # A run that ends some other way still gives the screen back.
    atexit.register(screen_log_hidden, False)
    log("Showing the install log on the screen")
    return True


def screen_log_hidden(ok=True):
    global _screen
    screen, _screen = _screen, None
    if screen is not None:
        screen.stop("Done. The screen comes back in a moment." if ok else
                    "Something went wrong; see logs/deltakit-updater.log.",
                    ok)


def sync_plugins():
    plugins = load_registry()
    state = load_state()
    try:
        selection, chosen_channels = read_selection()
    except configparser.Error as e:
        log("Can't read %s, so no plugins were changed: %s"
            % (os.path.basename(selection_file()), e))
        return
    renamed = former_name_map(plugins)
    if selection is not None:
        selection = rename_keys(selection, renamed)
    chosen_channels = rename_keys(chosen_channels, renamed)
    installed = {p["name"]: is_installed(p, state) for p in plugins}
    retired = set(p["name"] for p in plugins if p["retired"])
    # Plugins for other models: listed only where installed, so they can be
    # turned off; never installed here.
    model = printer_model()
    other = set(p["name"] for p in plugins
                if not fits_model(p, model) and not installed[p["name"]])
    for p in plugins:
        if p["name"] in other and (selection or {}).get(p["name"]):
            log("%s is not offered on this printer (%s); not installed"
                % (p["title"], model))
    plugins = [p for p in plugins if p["name"] not in other
               and (p["name"] not in retired or installed[p["name"]]
                    or (selection or {}).get(p["name"]))]
    choices, channels = {}, {}
    for p in plugins:
        wanted = None if selection is None else selection.get(p["name"])
        choices[p["name"]] = installed[p["name"]] if wanted is None else wanted
        if p["kind"] == "web":
            channels[p["name"]] = chosen_channels.get(p["name"], p["channel"])
    for name in sorted(set(selection or {}) - set(choices) - retired - other):
        log("%s: '%s' is not in the plugin list; ignored"
            % (os.path.basename(selection_file()), name))
    # Moved plugins: the old one goes, its successor comes in its place. The
    # successor's installer runs even if it is already there, since the old
    # uninstaller may remove files they share; the registry lists the old
    # one first, so it is removed first.
    reinstall = set()
    for p in plugins:
        new = p["replaced_by"]
        if new and new in choices and choices[p["name"]]:
            log("%s moved to %s; switching" % (p["title"], new))
            choices[p["name"]] = False
            choices[new] = True
            if installed[p["name"]]:
                reinstall.add(new)
    apply_recovery(plugins, choices)
    updates_off = set(renamed.get(n, n) for n in read_updates_off())
    write_selection(plugins, choices, channels, updates_off,
                    read_web_port80(), read_screen_log())

    todo = [p for p in plugins if choices[p["name"]] != installed[p["name"]]
            or p["name"] in reinstall]
    if todo:
        wait_moonraker(300)
        wait_until_idle()
        long_ones = [p for p in todo if p["screen_log"]]
        # The HelixScreen hook stops and starts the screen itself.
        shown = (long_ones and not any(p["hook"] == "helixscreen" for p in todo)
                 and screen_log_shown(", ".join(
                     ("Installing " if choices[p["name"]] else "Removing ")
                     + p["title"] for p in long_ones), plugins))
        try:
            for p in todo:
                if choices[p["name"]]:
                    install_plugin(p, state, channels.get(p["name"]))
                else:
                    remove_plugin(p, state)
        finally:
            if shown:
                screen_log_hidden(all(
                    is_installed(p, state) == choices[p["name"]]
                    for p in todo))
    else:
        log("Plugins match %s" % os.path.basename(selection_file()))
    # A FLSun firmware update can undo a hook's changes, e.g. the screen's
    # boot script.
    for p in plugins:
        if (p["kind"] == "web" and p not in todo
                and is_installed(p, state)):
            with watch_conf(p, state):
                call_hook(p, "at_boot")

    restart = write_update_entries(plugins, state, channels, updates_off)
    restart = ensure_component() or restart
    if not restart and component_outdated():
        if print_state() in ("printing", "paused"):
            log("The updated Moonraker component loads at Moonraker's next "
                "restart")
        else:
            log("Moonraker runs the previous Moonraker component")
            restart = True
    restart = ensure_include() or restart or _moonraker_restart
    # Plugin installers append their includes below the user file's.
    restart = ensure_user_conf() or restart
    if restart:
        restart_service("moonraker")
    moved_back = ensure_plugin_includes()
    if ensure_macros() or moved_back:
        if print_state() in ("printing", "paused"):
            log("The plugin macros load at Klipper's next restart")
        else:
            restart_service("klipper")


# ------------------------------------------------------- USB stick recovery

_recovery = []  # recovery files found by this run
_recovery_devs = {}  # each file's USB device
_recovery_prefix = {}  # each file's name prefix (RECOVERY_PREFIXES)
_recovery_applied = set()  # the ones sync_plugins read


def usb_mounts():
    """(device, mount point, read-only) for each mounted USB stick."""
    try:
        with open("/proc/mounts") as f:
            lines = [line.split() for line in f]
    except OSError:
        return []
    return [(dev, point.replace("\\040", " "), "ro" in opts.split(","))
            for dev, point, _fs, opts, *_ in lines
            if re.match(r"/dev/sd[a-z]", dev)]


def find_recovery_files():
    """deltakit_recovery.cfg (or flsun_recovery.cfg, its name before the
    DeltaKit rename) at the top of each mounted USB stick. The name is
    matched without case, since FAT sticks written elsewhere may change it."""
    found = []
    for dev, point, _ro in usb_mounts():
        try:
            names = os.listdir(point)
        except OSError:
            continue
        for n in names:
            for prefix in RECOVERY_PREFIXES:
                if n.lower() == prefix + RECOVERY_FILE:
                    found.append(os.path.join(point, n))
                    _recovery_devs[found[-1]] = dev
                    _recovery_prefix[found[-1]] = prefix
    return found


def recovery_name(path, name):
    """name with the prefix of the recovery file at path: the done file,
    the log and the restore folder go with the file's name."""
    return _recovery_prefix.get(path, RECOVERY_PREFIXES[0]) + name


def apply_recovery(plugins, choices):
    """Turns off the plugins that a USB stick's recovery file sets to
    no. It only turns plugins off: installing needs a network, which the
    printer may not have."""
    known = {p["name"] for p in plugins}
    renamed = former_name_map(plugins)
    for path in _recovery:
        log("Recovery file found: " + path)
        parser = configparser.ConfigParser(interpolation=None)
        try:
            with open(path, errors="replace") as f:
                text = f.read()
            # The [plugins] line is easy to leave out when writing it by hand.
            if not re.search(r"^\s*\[", text, re.M):
                text = "[plugins]\n" + text
            parser.read_string(text, path)
        except (OSError, configparser.Error) as e:
            # Left in place, so the stick's log shows this again until
            # the file is fixed.
            log("  Can't read it, so nothing was changed: %s" % e)
            continue
        _recovery_applied.add(path)
        if not parser.has_section("plugins"):
            if not parser.has_section("restore"):
                log("  It has no [plugins] section, so nothing was changed")
            continue
        for name in parser.options("plugins"):
            try:
                enabled = parser.getboolean("plugins", name)
            except ValueError:
                log("  '%s' is not yes or no; ignored" % name)
                continue
            if enabled:
                log("  '%s: yes' ignored; a recovery file only turns "
                    "plugins off" % name)
                continue
            name = renamed.get(name, name)
            names = sorted(known) if name == "all" else [name]
            if name != "all" and name not in known:
                log("  '%s' is not in the plugin list; ignored" % name)
                continue
            for n in names:
                if choices[n]:
                    log("  Turning off %s" % n)
                    choices[n] = False


def member_path(member):
    name = member.name
    return name[2:] if name.startswith("./") else name


def restore_top(name):
    """The RESTORE_PATHS entry that name is in, or None."""
    return next((p for p in RESTORE_PATHS
                 if name == p or name.startswith(p + "/")), None)


def restore_member_ok(name, links):
    """A backup may only hold files under RESTORE_PATHS, and nothing inside
    a symlink it also holds, which could point anywhere."""
    if name.startswith("/") or ".." in name.split("/"):
        return False
    if restore_top(name) is None:
        return False
    return not any(name.startswith(link + "/") for link in links)


def flashed_mcu_version():
    """The mainboard's firmware version if it isn't FLSun's, else None."""
    try:
        with open(FLSUN_KLIPPER_MCU_VERSION) as f:
            version = f.read().strip()
    except OSError:
        return None
    stock = (version in (STOCK_MCU_VERSION, STOCK_T1_VERSION)
             or version.startswith(STOCK_T1_VERSION + "-"))
    return version if version and not stock else None


def restore_backup(point, name, restore_dir):
    """Puts back the Klipper backup <name>.tar.gz from the stick's
    restore_dir folder (deltakit_restore or flsun_restore). The files it
    replaces are moved aside, not deleted. Returns True if it was
    restored."""
    import hashlib
    import tarfile
    if not BACKUP_NAME_RE.match(name):
        log("  restore '%s': not a backup name; ignored" % name)
        return False
    archive = os.path.join(point, restore_dir, name + ".tar.gz")
    try:
        with open(archive + ".sha256") as f:
            want = f.read().split()[0].lower()
        digest = hashlib.sha256()
        with open(archive, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
    except (OSError, IndexError) as e:
        log("  Can't read the backup %s: %s" % (archive, e))
        return False
    if digest.hexdigest() != want:
        log("  The backup %s doesn't match its .sha256; not restored"
            % archive)
        return False
    try:
        with tarfile.open(archive) as tar:
            names = [(member_path(m), m.issym() or m.islnk())
                     for m in tar.getmembers()]
    except (OSError, tarfile.TarError) as e:
        log("  Can't read the backup %s: %s" % (archive, e))
        return False
    links = {n for n, is_link in names if is_link}
    bad = [n for n, _ in names if not restore_member_ok(n, links)]
    if bad:
        log("  The backup holds files it may not restore (%s); not restored"
            % ", ".join(bad[:5]))
        return False
    tops = sorted({restore_top(n) for n, _ in names})
    wait_until_idle()
    log("  Restoring %s: %s" % (name, ", ".join(tops)))
    subprocess.call(["systemctl", "stop", "klipper"])
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for p in tops:
        path = "/" + p
        if os.path.lexists(path):
            os.replace(path, "%s.pre_restore-%s" % (path, stamp))
            log("  Moved %s aside to %s.pre_restore-%s" % (path, path, stamp))
    # No --acls: the T1's root filesystem doesn't support them, and tar then
    # warns about every file.
    if not run_logged(["tar", "--numeric-owner", "--xattrs",
                       "-xzpf", archive, "-C", "/"]):
        log("  Unpacking failed; the moved files are still beside it")
        return False
    # FLSUN_klipper points the klipper service at upstream Klipper with a
    # drop-in. A backup of FLSun's Klipper means running FLSun's again,
    # unless the mainboard was flashed and FLSun's can't talk to it.
    mcu = flashed_mcu_version()
    if "home/pi/klipper" in tops and mcu:
        log("  Keeping upstream Klipper: the mainboard runs firmware %s, "
            "which FLSun's Klipper can't talk to. Flash FLSun's firmware "
            "back, then run switch_klipper.sh stock --force" % mcu)
    elif ("home/pi/klipper" in tops
            and os.path.exists(FLSUN_KLIPPER_DROPIN)):
        os.replace(FLSUN_KLIPPER_DROPIN,
                   "%s.pre_restore-%s" % (FLSUN_KLIPPER_DROPIN, stamp))
        log("  Switched the klipper service back to FLSun's Klipper "
            "(FLSUN_klipper's drop-in kept as %s.pre_restore-%s)"
            % (FLSUN_KLIPPER_DROPIN, stamp))
    subprocess.call(["systemctl", "daemon-reload"])
    restart_service("klipper")
    log("  Restored %s" % name)
    return True


def apply_restore():
    """Restores the Klipper backups that a recovery file's [restore]
    section names (klipper: <backup name>)."""
    for path in _recovery:
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(path)
        except configparser.Error:
            continue  # apply_recovery already logged it
        if not parser.has_option("restore", "klipper"):
            continue
        _recovery_applied.add(path)
        name = parser.get("restore", "klipper").strip()
        log("Restore requested in %s: klipper: %s" % (path, name))
        restore_backup(os.path.dirname(path), name,
                       recovery_name(path, RESTORE_DIR))


def _mount(args):
    res = subprocess.run(["mount"] + args, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, universal_newlines=True)
    if res.returncode != 0:
        raise OSError(res.stdout.strip() or "mount failed")


@contextlib.contextmanager
def writable_stick(dev):
    """Yields a read-write mount point for the stick. FLSun's /etc/um mounts
    sticks read-write, but HelixScreen mounts them read-only and can get
    there first, and removing HelixScreen can unmount the stick."""
    mount = next(((p, ro) for d, p, ro in usb_mounts() if d == dev), None)
    if mount and not mount[1]:
        yield mount[0]
    elif mount:
        _mount(["-o", "remount,rw", mount[0]])
        try:
            yield mount[0]
        finally:
            os.sync()
            with contextlib.suppress(OSError):
                _mount(["-o", "remount,ro", mount[0]])
    else:
        point = tempfile.mkdtemp(prefix="deltakit_recovery.", dir="/run")
        try:
            _mount([dev, point])
            try:
                yield point
            finally:
                os.sync()
                subprocess.call(["umount", point])
        finally:
            with contextlib.suppress(OSError):
                os.rmdir(point)


def finish_recovery():
    """Renames each recovery file that was applied, so that it isn't applied
    again at every boot while the stick stays in, and writes this run's log
    beside it. A file the run never got to stays for the next run."""
    for path in _recovery:
        name = os.path.basename(path)
        try:
            with writable_stick(_recovery_devs[path]) as point:
                if path in _recovery_applied:
                    os.replace(os.path.join(point, name), os.path.join(
                        point, recovery_name(path, RECOVERY_DONE)))
                with open(os.path.join(
                        point, recovery_name(path, RECOVERY_LOG)), "w") as f:
                    f.write("\n".join(_collect or []) + "\n")
        except OSError as e:
            log("Couldn't update the USB stick %s: %s; remove the stick, or "
                "the file is applied again at the next boot"
                % (_recovery_devs[path], e))
    os.sync()


# ----------------------------------------------------------------- commands

def cmd_run(_args):
    global _collect, _recovery
    require_root("run")
    _lock = take_lock(LOCKS)
    open_log()
    try:
        moved = move_self()
    except OSError as e:
        log("Could not move %s to %s: %s" % (SELF_OLD_DIR, SELF_DIR, e))
        moved = False
    if moved:
        # Start again from the new folder. The locks and the log are not
        # inherited, so the new run takes them again.
        script = os.path.join(SELF_DIR, SELF_SCRIPT)
        log("Starting the run again from " + script)
        os.execv(sys.executable,
                 [sys.executable, script] + sys.argv[1:])
    _recovery = find_recovery_files()
    if _recovery:
        _collect = []  # written to the USB stick at the end
    log("DeltaKit Updater run started")
    if getattr(_args, "screen_log", False):
        screen_log_shown("Installing DeltaKit Updater")
    # Left behind if a run was killed part way.
    for path in (SUDOERS, SUDOERS_OLD):
        with contextlib.suppress(FileNotFoundError):
            os.remove(path)
    if _recovery:
        try:
            apply_restore()
        except Exception:
            log("apply_restore failed:\n%s" % traceback.format_exc())
    for step in (rename_self, fix_hosts, fix_failed_units, fix_camera_hub,
                 fix_certificates, check_git, ensure_units, fix_web_clients, fix_nginx_logs,
                 fix_old_logs, fix_config_backups, fix_renamed_plugins,
                 fix_renamed_repos, fix_moonraker_packages, fix_user_conf,
                 sync_plugins,
                 fix_refresh_times):
        try:
            step()
        except Exception:
            log("%s failed:\n%s" % (step.__name__, traceback.format_exc()))
    if _moonraker_restart:
        # A step changed Moonraker's config, and sync_plugins stopped
        # before its restart.
        restart_service("moonraker")
    log("DeltaKit Updater run finished")
    screen_log_hidden()
    if _recovery:
        finish_recovery()


def cmd_usb(args):
    """Started for a USB stick: on the T1 and S1 once FLSun's mount unit has
    mounted it, on the V400 by a udev rule while FLSun's mount is still on
    its way. Waits for the stick to be mounted, then runs."""
    deadline = time.time() + USB_MOUNT_WAIT
    while not usb_mounts():
        if time.time() > deadline:
            return
        time.sleep(0.5)
    cmd_run(args)


def cmd_web_apply(_args):
    """Installs releases that the Moonraker component downloaded. Each
    request names a plugin; its path and options come from
    extra_plugins.moonraker.conf, never from the request."""
    global _collect
    require_root("web-apply")
    _lock = take_lock(WEB_LOCKS)
    open_log()
    plugins = {p["name"]: p for p in load_registry() if p["kind"] == "web"}
    # The Moonraker component from before the DeltaKit rename, still
    # running until Moonraker restarts, downloads into the old folder.
    requests = sorted(set(os.path.realpath(r) for d in (STAGING, STAGING_OLD)
                          for r in glob.glob(os.path.join(d, "*.request.json"))))
    for request in requests:
        staging = os.path.dirname(request)
        _collect = []
        outcome = {"ok": False}
        try:
            with open(request) as f:
                data = json.load(f)
            os.remove(request)
            p = plugins.get(data.get("name"))
            zip_path = os.path.realpath(data.get("zip", ""))
            if p is None:
                raise RuntimeError("%r is not in extra_plugins.moonraker.conf"
                                   % data.get("name"))
            if os.path.dirname(zip_path) != staging:
                raise RuntimeError("the download is not in " + staging)
            log("Update requested: %s %s" % (p["title"], data.get("version")))
            apply_release(p, zip_path)
            outcome["ok"] = True
        except Exception as e:
            log("Update failed: %s" % e)
            outcome["error"] = str(e)
        outcome["log"] = _collect
        _collect = None
        name = re.sub(r"\.request\.json$", "", os.path.basename(request))
        result = os.path.join(staging, name + ".result.json")
        with open(result + ".tmp", "w") as f:
            json.dump(outcome, f)
        give_to_user(result + ".tmp")
        os.replace(result + ".tmp", result)


def cmd_list(_args):
    plugins = load_registry()
    state = load_state()
    try:
        selection, channels = read_selection()
    except configparser.Error:
        selection, channels = {}, {}
    selection = selection or {}
    print("%-22s %-10s %-7s %-7s %s"
          % ("PLUGIN", "INSTALLED", "CHOSEN", "CHANNEL", "SOURCE"))
    for p in plugins:
        chosen = selection.get(p["name"])
        print("%-22s %-10s %-7s %-7s %s" % (
            p["name"], "yes" if is_installed(p, state) else "no",
            "-" if chosen is None else ("yes" if chosen else "no"),
            channels.get(p["name"], p.get("channel", "-")),
            plugin_url(p)))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("run", help="repair, then install or remove plugins")
    run.add_argument("--screen-log", action="store_true",
                     help="show the whole run's log on the touchscreen")
    sub.add_parser("usb", help="wait for a USB stick to be mounted, then run")
    sub.add_parser("web-apply", help="install downloaded remote releases")
    sub.add_parser("list", help="show the plugins")
    args = parser.parse_args()
    commands = {"run": cmd_run, "usb": cmd_usb, "web-apply": cmd_web_apply,
                "list": cmd_list}
    if args.command not in commands:
        parser.print_help()
        sys.exit(2)
    commands[args.command](args)


if __name__ == "__main__":
    main()
