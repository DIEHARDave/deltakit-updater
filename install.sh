#!/bin/bash
# DeltaKit Updater installer for the FLSun T1 Pro, T1, S1, S1 Pro and V400.
# Run as the pi user from the cloned repo: ~/deltakit-updater/install.sh
# Safe to re-run, e.g. after a FLSun firmware update.
#
# The V400 (Speeder Pad, Ubuntu 20.04) keeps FLSun's older folder layout,
# ~/klipper_config/printer_1; legacy_layout.sh makes ~/printer_data out of
# links into it, moving nothing. Its 2022 Moonraker is too old for the
# Updater's Moonraker component, so DeltaKit Moonraker goes on first.

set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
CONFIG_DIR="${HOME}/printer_data/config"
MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
SELF_CONF="${CONFIG_DIR}/deltakit-updater.conf"
GENERATED="${CONFIG_DIR}/deltakit-updater-plugins.conf"
ASVC="${HOME}/printer_data/moonraker.asvc"
SERVICE="deltakit-updater"
# The names from before the DeltaKit rename (FLSUN_Updater)
OLD_DIR="${HOME}/FLSUN_Updater"
OLD_SERVICE="flsun_updater"
MOONRAKER_DIR="${HOME}/moonraker"
DELTAKIT_MOONRAKER_DIR="${HOME}/deltakit-moonraker"
# A clone from before the DeltaKit rename: reuse it in place (the Updater's
# rename move renames the folder later, leaving a link).
[ -d "${HOME}/FLSUN_moonraker/.git" ] && [ ! -e "$DELTAKIT_MOONRAKER_DIR" ] \
    && DELTAKIT_MOONRAKER_DIR="${HOME}/FLSUN_moonraker"
DELTAKIT_MOONRAKER_URL="https://github.com/DIEHARDave/deltakit-moonraker.git"

msg() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || die "run as the pi user, not root (sudo is used where needed)"
# For unattended runs: SUDO_ASKPASS=<script that prints pi's password>
# makes every sudo here, and in the scripts this runs (DeltaKit Moonraker's
# installer on the V400), ask it instead of the terminal.
if [ -n "${SUDO_ASKPASS:-}" ]; then
    sudo() { command sudo -A "$@"; }
    export -f sudo
fi
# A clone made with the README from before the DeltaKit rename: move it
# to its new name, leaving a link, and go on from there.
if [ "$REPO_DIR" = "$OLD_DIR" ] && [ ! -L "$OLD_DIR" ] && [ ! -e "${HOME}/deltakit-updater" ]; then
    msg "Moving ${OLD_DIR} to ${HOME}/deltakit-updater (its DeltaKit name)"
    mv "$OLD_DIR" "${HOME}/deltakit-updater"
    ln -s "${HOME}/deltakit-updater" "$OLD_DIR"
    exec "${HOME}/deltakit-updater/install.sh" "$@"
fi
# The services point at this path.
[ "$REPO_DIR" = "${HOME}/deltakit-updater" ] \
    || die "clone the repo to ${HOME}/deltakit-updater (it is at $REPO_DIR)"
[ -x /usr/bin/python3 ] || die "/usr/bin/python3 not found"

# The V400's Ubuntu image keeps its clock with systemd-timesyncd and has
# git's https support; prepare.sh and flsun-timesync fix FLSun's Debian
# image on the T1 and S1.
UBUNTU=""
if grep -qs '^ID=ubuntu' /etc/os-release; then
    UBUNTU=1
fi

# A no-op on a printer with its own ~/printer_data.
bash "${REPO_DIR}/legacy_layout.sh" setup updater
[ -f "$MOONRAKER_CONF" ] || die "$MOONRAKER_CONF not found"

if [ -z "$UBUNTU" ]; then
    # Clock, certificates and git https support, shared with the other
    # FLSun plugins; see prepare.sh.
    "${REPO_DIR}/prepare.sh"
fi

# The Moonraker component needs Moonraker's update_manager/common.py,
# which FLSun's 2023 Moonraker (T1, S1) has and the V400's 2022 one doesn't.
if [ ! -f "${MOONRAKER_DIR}/moonraker/components/update_manager/common.py" ]; then
    msg "This printer's Moonraker is too old for the DeltaKit Updater; installing DeltaKit Moonraker first"
    msg "(it builds Python from source: allow an hour or more)"
    if [ ! -d "${DELTAKIT_MOONRAKER_DIR}/.git" ]; then
        git clone "$DELTAKIT_MOONRAKER_URL" "$DELTAKIT_MOONRAKER_DIR" \
            || die "could not clone $DELTAKIT_MOONRAKER_URL"
    fi
    "${DELTAKIT_MOONRAKER_DIR}/install.sh"
    [ -f "${MOONRAKER_DIR}/moonraker/components/update_manager/common.py" ] \
        || die "DeltaKit Moonraker didn't install; see its messages above"
fi

if [ -z "$UBUNTU" ]; then
    msg "Installing the boot service that sets the clock"
    sudo install -m 755 "${REPO_DIR}/system/flsun-timesync" /usr/local/bin/flsun-timesync
    sudo install -m 644 "${REPO_DIR}/system/flsun-timesync.service" /etc/systemd/system/flsun-timesync.service
fi

msg "Installing the updater service"
chmod 755 "${REPO_DIR}/deltakit_updater.py" "${REPO_DIR}/flsun_updater.py"
# The services from before the DeltaKit rename; the new ones answer to
# their names (Alias=).
if [ -f "/etc/systemd/system/${OLD_SERVICE}.path" ]; then
    sudo systemctl disable --now "${OLD_SERVICE}.path" > /dev/null 2>&1 || true
fi
if [ -f "/etc/systemd/system/${OLD_SERVICE}.service" ] && [ ! -L "/etc/systemd/system/${OLD_SERVICE}.service" ]; then
    sudo systemctl disable "${OLD_SERVICE}.service" > /dev/null 2>&1 || true
fi
for unit in "${OLD_SERVICE}.path" "${OLD_SERVICE}.service" "${OLD_SERVICE}_web.service"; do
    [ -L "/etc/systemd/system/${unit}" ] || sudo rm -f "/etc/systemd/system/${unit}"
done
sudo install -m 644 "${REPO_DIR}/system/${SERVICE}.service" "/etc/systemd/system/${SERVICE}.service"
sudo install -m 644 "${REPO_DIR}/system/${SERVICE}.path" "/etc/systemd/system/${SERVICE}.path"
sudo install -m 644 "${REPO_DIR}/system/${SERVICE}-web.service" "/etc/systemd/system/${SERVICE}-web.service"
sudo systemctl daemon-reload
if [ -z "$UBUNTU" ]; then
    sudo systemctl enable flsun-timesync.service > /dev/null 2>&1
fi
sudo systemctl enable "${SERVICE}.service" "${SERVICE}.path" "${SERVICE}-web.service" > /dev/null 2>&1
sudo systemctl restart "${SERVICE}.path"

msg "Adding the Moonraker update manager entries"
# A printer set up before the DeltaKit rename has flsun_updater.conf and
# flsun_updater_plugins.conf: the run below moves them to the new names,
# with their includes, and the allowed service.
if [ ! -f "${CONFIG_DIR}/flsun_updater.conf" ]; then
    [ -f "$SELF_CONF" ] || cp "${REPO_DIR}/config/deltakit-updater.conf" "$SELF_CONF"
    # Let Moonraker restart the service after an update.
    if [ -f "$ASVC" ] && ! grep -qx "$SERVICE" "$ASVC"; then
        # FLSun's file has no final newline.
        [ -z "$(tail -c 1 "$ASVC")" ] || echo >> "$ASVC"
        echo "$SERVICE" >> "$ASVC"
    fi
fi
confs="deltakit-updater.conf"
if [ ! -f "${CONFIG_DIR}/flsun_updater_plugins.conf" ]; then
    # Entries for listed plugins that don't add their own; rewritten on
    # each run.
    [ -f "$GENERATED" ] || : > "$GENERATED"
    confs="$confs deltakit-updater-plugins.conf"
fi
for conf in $confs; do
    [ -f "${CONFIG_DIR}/${conf}" ] || continue
    if ! grep -q "^\[include ${conf//./\\.}\]" "$MOONRAKER_CONF"; then
        [ -f "${MOONRAKER_CONF}.deltakit-updater.bak" ] \
            || cp "$MOONRAKER_CONF" "${MOONRAKER_CONF}.deltakit-updater.bak"
        printf '\n[include %s]\n' "$conf" >> "$MOONRAKER_CONF"
    fi
done

msg "Restarting Moonraker"
sudo systemctl restart moonraker

# The run also links the Moonraker component and the plugin macros, and
# restarts Klipper to load the macros unless a print is running.
msg "Running the updater"
sudo /usr/bin/python3 "${REPO_DIR}/deltakit_updater.py" run --screen-log

msg "Done. Turn plugins on and off with ENABLE_PLUGIN NAME=<plugin> and"
msg "DISABLE_PLUGIN NAME=<plugin> (LIST_PLUGINS shows them), or by editing"
msg "deltakit_plugins.cfg in Mainsail's or Fluidd's config files."
