#!/bin/bash
# Removes the DeltaKit Updater. Plugins it installed stay installed; remove
# them first with DISABLE_PLUGIN NAME=<plugin> if you don't want them.
# Restarts Klipper, so don't run it during a print.
#
# Removes the names from before the DeltaKit rename (FLSUN_Updater,
# flsun_updater) too.

set -e

CONFIG_DIR="${HOME}/printer_data/config"
MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
ASVC="${HOME}/printer_data/moonraker.asvc"
SERVICE="deltakit-updater"
OLD_SERVICE="flsun_updater"

msg() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mWARNING:\033[0m %s\n' "$*"; }

[ "$(id -u)" -ne 0 ] || { echo "run as the pi user, not root" >&2; exit 1; }

msg "Removing the updater service"
sudo systemctl disable --now "${SERVICE}.path" "${SERVICE}.service" \
    "${OLD_SERVICE}.path" "${OLD_SERVICE}.service" > /dev/null 2>&1 || true
sudo systemctl disable "${SERVICE}-web.service" > /dev/null 2>&1 || true
for unit in "${SERVICE}.path" "${SERVICE}.service" "${SERVICE}-web.service" \
        "${SERVICE}-usb.service" "${OLD_SERVICE}.path" "${OLD_SERVICE}.service" \
        "${OLD_SERVICE}_web.service" "${OLD_SERVICE}_usb.service"; do
    sudo rm -f "/etc/systemd/system/${unit}"
done
sudo rm -f /etc/systemd/system/usb-mount@.service.d/deltakit-updater.conf \
    /etc/systemd/system/u-mount@.service.d/deltakit-updater.conf \
    /etc/systemd/system/usb-mount@.service.d/flsun_updater.conf \
    /etc/systemd/system/u-mount@.service.d/flsun_updater.conf \
    /etc/udev/rules.d/99-deltakit-updater-usb.rules \
    /etc/udev/rules.d/99-flsun-updater-usb.rules
sudo udevadm control --reload 2> /dev/null || true
sudo rm -f /etc/sudoers.d/zz-deltakit-updater /etc/sudoers.d/zz-flsun-updater
sudo systemctl daemon-reload

for conf in deltakit-updater-plugins.conf flsun_updater_plugins.conf; do
    if grep -q '^\[update_manager' "${CONFIG_DIR}/${conf}" 2>/dev/null; then
        warn "plugins listed in ${conf} stay installed but no longer appear in the update manager"
    fi
done

msg "Removing the plugin macros"
for cfg in printer.cfg deltakit_plugin_includes.cfg; do
    [ -f "${CONFIG_DIR}/${cfg}" ] || continue
    sed -i -e '/^\[include deltakit-updater-macros\.cfg\]/d' \
        -e '/^\[include flsun_updater_macros\.cfg\]/d' "${CONFIG_DIR}/${cfg}"
done
rm -f "${CONFIG_DIR}/deltakit-updater-macros.cfg" "${CONFIG_DIR}/flsun_updater_macros.cfg"

msg "Removing the Moonraker component"
rm -f "${HOME}/moonraker/moonraker/components/deltakit.py" \
    "${HOME}/moonraker/moonraker/components/flsun_plugins.py"
rm -rf "${HOME}/printer_data/deltakit-updater" "${HOME}/printer_data/flsun_updater"

msg "Removing the Moonraker settings"
sed -i -e '/^\[include deltakit-updater\.conf\]/d' \
    -e '/^\[include deltakit-updater-plugins\.conf\]/d' \
    -e '/^\[include flsun_updater\.conf\]/d' \
    -e '/^\[include flsun_updater_plugins\.conf\]/d' "$MOONRAKER_CONF"
rm -f "${CONFIG_DIR}/deltakit-updater.conf" "${CONFIG_DIR}/deltakit-updater-plugins.conf" \
    "${CONFIG_DIR}/flsun_updater.conf" "${CONFIG_DIR}/flsun_updater_plugins.conf" \
    "${CONFIG_DIR}/flsun_plugins.cfg" "${CONFIG_DIR}/deltakit_plugins.cfg" \
    "${HOME}/printer_data/deltakit-updater-state.json" \
    "${HOME}/printer_data/flsun_updater_state.json"
if [ -f "$ASVC" ]; then
    sed -i -e "/^${SERVICE}\$/d" -e "/^${OLD_SERVICE}\$/d" "$ASVC"
fi

# The flsun-timesync boot service is left in place on purpose: a correct
# clock helps everything else on the printer too, and the other DeltaKit
# plugins use the same service. So is 11-deltakit-camera.rules, which lets a
# camera work behind a USB hub.

msg "Restarting Moonraker and Klipper"
sudo systemctl restart moonraker
sudo systemctl restart klipper

# The V400: ~/printer_data goes once no DeltaKit part uses it.
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
if [ -f "${HOME}/printer_data/.deltakit_legacy_layout" ]; then
    rm -f "${HOME}/printer_data/logs/deltakit-updater.log" \
        "${HOME}/printer_data/logs/flsun_updater.log"
    bash "${REPO_DIR}/legacy_layout.sh" remove updater
fi

[ -L "${HOME}/FLSUN_Updater" ] && rm -f "${HOME}/FLSUN_Updater"
msg "Done. Delete ~/deltakit-updater to finish."
