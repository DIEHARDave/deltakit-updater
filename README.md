<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/deltakit-updater-logo-dark.png">
    <img src="docs/logo/deltakit-updater-logo.png" alt="DeltaKit Updater logo: a delta printer with a updater badge" width="520">
  </picture>
</p>

# DeltaKit Updater (deltakit-updater)

*Formerly FLSUN_Updater. Part of DeltaKit, the plugin family for FLSun printers. Since v0.11.0 its names on the printer are DeltaKit's too (`~/deltakit-updater`, `deltakit_plugins.cfg`, `logs/deltakit-updater.log`); a printer set up earlier moves to them by itself on its first run after the update, and the old names keep working.*

> **Parts:** the printers, boards, readers and other gear that go with this project are listed at [projects.die-hard.net/gear](https://projects.die-hard.net/gear) (Amazon affiliate links).
>
> **New here?** The [DeltaKit getting started guide](https://projects.die-hard.net/guides/deltakit-getting-started) shows what DeltaKit does for your FLSun printer and how to get going.

Installs, updates and removes plugins from Mainsail, Fluidd or a macro, and fixes the parts of FLSun's system image that stop updates from working. **Both the FLSun T1 Pro and the regular (non-Pro) T1 are fully supported**, and the **FLSun V400 (Speeder Pad)** is [supported too, tested on a real V400](#the-v400-speeder-pad). The **S1 and S1 Pro** are still [EXPERIMENTAL](#the-s1-and-s1-pro-experimental).

## The regular T1 (not Pro): fully supported

**Tested on a regular T1 by a T1 owner** ([#1](https://github.com/DIEHARDave/deltakit-updater/issues/1)), running the standard T1 Pro config since the first release:

- **Works:** DeltaKit Updater's own fixes, HelixScreen and all the plugins.
- **Pro-only features do nothing:** the T1 has no chamber light or other Pro extras, so the macros for them have nothing to switch. Nothing breaks.
- **Flashing the mainboard works on a T1** (DeltaKit Klipper's [mcu/](https://github.com/DIEHARDave/deltakit-klipper/tree/main/mcu)), confirmed 2026-11-16. The T1's mainboard has no bootloader, unlike the T1 Pro's, so the same guided script (`sudo python3 ~/deltakit-klipper/mcu/mcu_update.py`) detects it and uses a T1-specific path. After the flash, the ADXL345 and `MEASURING_RESONANCES` work as on the T1 Pro. See [DeltaKit Klipper's T1 notes](https://github.com/DIEHARDave/deltakit-klipper/blob/main/mcu/README.md#the-regular-t1-no-bootloader).

The T1 and the T1 Pro run the same system image and report the same board (`cat /proc/device-tree/model` gives `Rockchip RV1126 EVB DDR3 V13 Board flsun` on both; the chip itself is an RV1109, Rockchip's dual-core RV1126), so DeltaKit Updater can't tell them apart and doesn't need to.

**If you have a T1, reports are welcome**, especially of a T1 rollback (not tried on real hardware yet), by [opening an issue](https://github.com/DIEHARDave/deltakit-updater/issues/new).

## The S1 and S1 Pro: EXPERIMENTAL

**Nobody has run DeltaKit Updater on an S1 or S1 Pro yet.** The S1s have the same kind of Linux board as the T1 (Rockchip RV1126 family, armv7, Debian 10, Python 3.7, the same `/home/pi` layout), and their mainboards run the T1 Pro's and the regular T1's firmware. Nothing in DeltaKit Updater, DeltaKit Moonraker or DeltaKit Klipper checks for a T1, so they should install the same way. The S1 config for upstream Klipper is in [DeltaKit Klipper](https://github.com/DIEHARDave/deltakit-klipper#flsun-s1-and-s1-pro-experimental) from v0.2.0.

If you try it on an S1:

- **Start with only `deltakit-moonraker` and `deltakit-klipper`.** Turn on other plugins once those work.
- **Leave `flsun_macros` off.** DeltaKit Macros was written for the T1. Its `PID_BED` would replace the S1's, which tunes both bed zones. Its `PRINT_START` and `PRINT_END` don't know about the S1's second bed zone.
- **The other plugins** haven't been checked against the S1. The ones that run only on the Linux board (timelapse, remote screen, theme, Fluidd, diehard-pushraker) should work as on the T1. DeltaKit AFC hasn't been looked at for the S1.
- **HelixScreen** is set up for the S1's 1024x600 screen, from FLSun's firmware files only: see [HelixScreen on the S1](#helixscreen-on-the-s1-and-s1-pro-experimental). Try it last, with ssh working first.

**Please report what you find**, problems or success, by [opening an issue](https://github.com/DIEHARDave/deltakit-updater/issues/new). Include the model (S1 or S1 Pro), FLSun's firmware version, the plugins you turned on and what happened. For Klipper problems, the [DeltaKit Klipper issues](https://github.com/DIEHARDave/deltakit-klipper/issues) are the better place, with `~/printer_data/logs/klippy.log`.

## The V400 (Speeder Pad)

**Tested on a real V400.** DeltaKit Updater, DeltaKit Moonraker, DeltaKit Klipper and HelixScreen all run on a V400 (built from FLSun's Speeder Pad image V1.4), on FLSun's stock mainboard firmware. The V400's mainboard runs the same firmware as the T1 Pro, but its Linux board is different:

- **The Speeder Pad** runs Ubuntu 20.04 on an Allwinner board, with KlipperScreen as its screen. DeltaKit Updater tells it apart by FLSun's `printername.cfg` (`Flsun-V400`).
- **FLSun's older folder layout** (`~/klipper_config/printer_1`, `~/klipper_logs`, `~/gcode_files`) stays where it is. The installer makes `~/printer_data` out of links into it, shared with [DeltaKit Moonraker](https://github.com/DIEHARDave/deltakit-moonraker#flsun-v400-speeder-pad) and [DeltaKit Klipper](https://github.com/DIEHARDave/deltakit-klipper#the-speeder-pads-folders). FLSun's factory reset, USB and printer-switch scripts keep working, and uninstalling the last DeltaKit part removes `~/printer_data` again.
- **FLSun's 2022 Moonraker is too old** for DeltaKit Updater's Moonraker component, so the installer installs [DeltaKit Moonraker](https://github.com/DIEHARDave/deltakit-moonraker#flsun-v400-speeder-pad) first. On the V400 that builds Python 3.13 on the printer: allow an hour or more.
- **The clock and git fixes** below are for the T1's Debian 10 image. Ubuntu's own time service and git work, so they're skipped.

**Only some plugins are offered on the V400:** `deltakit-moonraker`, `deltakit-klipper`, `flsun_theme`, `deltakit-timelapse`, `diehard-pushraker` and `helixscreen` ([HelixScreen on the V400](#helixscreen-on-the-v400)). The others depend on the T1's and S1's screen or system image, or haven't been checked on a V400 yet, so they aren't listed there. Each plugin's printers are in its `deltakit_models` option in [extra_plugins.moonraker.conf](extra_plugins.moonraker.conf).

**FLSun's Super Racer isn't supported yet,** nor are the Speeder Pad's other printers. The installer stops on them before changing anything. If yours is a V400 and is refused, run it as `FLSUN_KLIPPER_MODEL=v400 ~/deltakit-updater/install.sh`.

[Recovery from a USB stick](#recovery-from-a-usb-stick) is set up for the V400 but hasn't been tried on one.

**OrcaSlicer profile:** subscribe to the V400 printer profile set up for these plugins: **https://cloud.orcaslicer.com/b/447643b6f497**

**Please report what you find**, problems or success, by [opening an issue](https://github.com/DIEHARDave/deltakit-updater/issues/new). Include the Speeder Pad image version (`#Vol:` at the top of FLSun's `printer.cfg`), the installer's output and what happened.

### If you can't SSH into the Speeder Pad

Installing needs SSH as `pi`. **Try FLSun's default passwords first:** `ssh pi@<printer-ip>` with `flsun_123` (V1.4 image), then `flsun` (older images).

If neither works, use a USB stick. On a Speeder Pad whose password you don't have — a used V400 the previous owner changed, or one with SSH switched off — you can turn SSH back on from a USB stick, because FLSun's image runs an unsigned `update.bin` from the stick as root at boot. This is only for a printer you own.

1. Download [**`update.bin`**](https://github.com/DIEHARDave/deltakit-updater/raw/main/tools/v400-ssh-enable/update.bin) and copy it to the top folder of a FAT32 USB stick. Keep the name exactly `update.bin`.
2. Plug the stick into the Speeder Pad and turn the printer off and on.
3. Wait about a minute. It writes a log to the stick and to `~/gcode_files/v400_update.log`.
4. SSH in: `ssh pi@<printer-ip>` — the password is now `deltakit` (so is `root`'s).

**Change the password right away** with `passwd` (and again as `root`), especially before the printer is on a network you don't trust: `update.bin` sets a known default password and turns on password SSH. Then remove the stick. What it runs is [`tools/v400-ssh-enable/update.sh`](tools/v400-ssh-enable/); it only enables SSH and sets that password, nothing else.

## What it fixes

FLSun's system image can't reach GitHub as shipped, and its update manager can't update Mainsail. DeltaKit Updater fixes this at install and again at every boot:

- **Clock.** The printer starts with a stale date on every boot and never syncs, so every HTTPS connection fails. A boot service sets the clock.
- **Certificates.** The `/etc/ssl/certs` links are missing, so curl rejects every certificate. They're rebuilt.
- **git.** git's https support was deleted. It's reinstalled.
- **Mainsail updates.** FLSun ships `~/mainsail` owned by root, but Moonraker runs as `pi`, so updating Mainsail fails with `Permission denied`. The folder is given to `pi`.
- **Stuck update checks.** If the update manager last checked while the clock was wrong, its certificate checks failed and its next automatic check can be years away. Those checks are run again.
- **Release updates (`type: web`).** FLSun's older Moonraker downloads the wrong file from a release, loses files listed in `persistent_files` that sit in subfolders, drops the executable bits, and can't update folders owned by root. DeltaKit Updater's Moonraker component handles these entries instead.
- **`sudo: unable to resolve host`.** The printer's hostname is added to `/etc/hosts`, and `localhost` where it is missing (the V400).
- **Failed services.** Three of FLSun's services fail at every boot and show in `systemctl --failed`: `adbd` (FLSun deleted its script), `monitor` (FLSun's `/etc/monitor` has a syntax error, so it never runs) and `systemd-modules-load` (`/etc/modules` lists Raspberry Pi drivers this board doesn't have). The first two are disabled and the driver lines are commented out, with the original kept as `/etc/modules.flsun`. Each is only changed while it's broken, so if a FLSun firmware update fixes one, it's left alone.
- **Camera behind a USB hub.** FLSun's camera service only starts for a camera plugged straight into the printer. The Updater adds a udev rule (`/etc/udev/rules.d/11-deltakit-camera.rules`) so it also starts behind a hub.
- **Camera error log filling the drive.** FLSun's nginx config has `error_log off;` in its webcam locations, but nginx has no `off` setting there: it writes to a file named `/usr/share/nginx/off` instead. Whenever the camera is unplugged or restarting, every snapshot request adds a line, about 30 MB a day, and nothing ever rotates or removes it (it can reach hundreds of MB). The lines are changed to `error_log /dev/null crit;` and the file is deleted.
- **Old Klipper logs.** FLSun's Klipper leaves `klippy.log.1` to `.3` (150 MB) behind, and upstream Klipper ([DeltaKit Klipper](https://github.com/DIEHARDave/deltakit-klipper)) never removes them. FLSun's boot script empties the whole logs folder once it passes 200 MB, so they cost you your current logs too. Numbered logs not written in a week are deleted.
- **Old config backups.** Every `SAVE_CONFIG` (calibration, bed mesh, PID tune...) makes Klipper copy your config to `printer-YYYYMMDD_HHMMSS.cfg`, and nothing ever removes them; the T1 arrives with dozens from FLSun's factory calibration, which clutter the config list in Mainsail and Fluidd. Only the newest 5 of each config (`printer.cfg`, `printer_upstream.cfg`, ...) are kept.

## Plugins

The plugin list is [extra_plugins.moonraker.conf](extra_plugins.moonraker.conf): Moonraker `[update_manager]` entries. Most are `git_repo` pointers to a plugin's repo, and `type: web` entries install another project's GitHub releases directly.

| Plugin | What it does |
| --- | --- |
| `deltakit-timelapse` | [DeltaKit Timelapse](https://github.com/DIEHARDave/deltakit-timelapse): timelapse videos in Mainsail with no need for FLSun phone app to retrive videos. |
| `deltakit-remotescreen` | [DeltaKit Remote Screen](https://github.com/DIEHARDave/deltakit-remotescreen): view and control the touchscreen from a browser at `http://<printer-ip>/screen/` |
| `flsun_notify` | **Retired**, use `diehard-pushraker`. [FLSUN_notify](https://github.com/DIEHARDave/FLSUN_notify) is archived. It keeps working where it's installed, and it stays listed there so you can turn it off: set `flsun_notify: no` and `diehard-pushraker: yes`. Once removed, it is no longer listed. |
| `flsun_macros` | [DeltaKit Macros](https://github.com/DIEHARDave/deltakit-macros): `PRINT_START` and `PRINT_END` (heat soak and Z offset per material, a bed mesh per bed temperature, a prime line), pause at layer (`SET_PAUSE_AT_LAYER`), and macros for filament, PID tuning and the chamber light. The Orca profile below needs it. T1 only for now: leave it off on the S1s ([why](#the-s1-and-s1-pro-experimental)). |
| `flsun_theme` | [DeltaKit Theme](https://github.com/DIEHARDave/deltakit-theme): FLSun's theme (logo and backgrounds) for Mainsail, and as the FLSUN theme in Fluidd; your previous theme folders are backed up and put back when you disable it |
| `fluidd` | [Fluidd](https://github.com/fluidd-core/fluidd) at `http://<printer-ip>:81`, beside Mainsail on port 80, from Fluidd's own releases. Both show the same cameras, and DeltaKit Remote Screen's `/screen/` works in both. The `WEB` macro swaps the two ports; see [Mainsail or Fluidd on port 80](#mainsail-or-fluidd-on-port-80). |
| `deltakit-moonraker` | [DeltaKit Moonraker](https://github.com/DIEHARDave/deltakit-moonraker): current upstream Moonraker in place of FLSun's 2023 version, updated from the update manager afterwards. It installs Python 3.13 beside the system's 3.7 and puts back the compiler FLSun removed. The install takes about 10 minutes, and Moonraker is down for the last minute. |
| `deltakit-klipper` | [DeltaKit Klipper](https://github.com/DIEHARDave/deltakit-klipper): current upstream Klipper (v0.13 and v0.14) in place of FLSun's 2022 fork, without flashing the mainboard. FLSun's Klipper stays installed beside it, and one command switches between them. Needs `deltakit-moonraker` (see below). S1 and S1 Pro: EXPERIMENTAL. |
| `flsun_pushraker` | **Retired**, use `diehard-pushraker`. [FLSUN_pushraker](https://github.com/DIEHARDave/FLSUN_pushraker) is archived. It keeps working where it's installed, and it stays listed there so you can turn it off (once removed, it is no longer listed): set `flsun_pushraker: no` and `diehard-pushraker: yes` (in one go is fine: the old one is removed first). Your notification settings carry over. |
| `diehard-pushraker` | [diehard-pushraker](https://github.com/DIEHARDave/diehard-pushraker): push notifications from [pushraker](https://github.com/noon92/pushraker) with a camera snapshot to ntfy, Pushover, Gotify, Telegram, Discord, a webhook or email, for print start, pause, progress, first layer, complete, cancel, faults and more, plus Discord status cards and a daily update notice with update buttons. Set up on its own page at `http://<printer-ip>/notifications/` (also on Fluidd's port 81), with no restart. Needs `deltakit-moonraker`. The same plugin runs on Kiln OS and Zmod. |
| `lanetag-klipper` | [LaneTag for Klipper](https://github.com/DIEHARDave/lanetag-klipper) (formerly `lanetag-nfc` and FLSUN_NFC): NFC/RFID filament tags (Spoolman, OpenPrintTag, OpenSpool, Bambu, Creality, Snapmaker and more) from a USB reader (PN532, ACR122U, ...) or a [LaneTag](https://github.com/DIEHARDave/LaneTag) Wi-Fi reader. Scan a spool and it becomes Moonraker's active Spoolman spool, and its material and color go to lane_data for OrcaSlicer and HelixScreen. Works with FLSun's Klipper and with `deltakit-klipper`. |
| `printwarden-klipper` | The printer side of [PrintWarden](https://github.com/DIEHARDave/PrintWarden), a failure detection server: [printwarden-klipper](https://github.com/DIEHARDave/printwarden-klipper) checks the bed before each print, and shows PrintWarden's alerts and the bed check on HelixScreen. Needs a PrintWarden server. |
| `lanetag-nfc` | Retired: renamed `lanetag-klipper`, which replaces it at the next update with the same settings. |
| `flsun_nfc` | Retired: moved to `lanetag-klipper`, which replaces it at the next update with the same settings. |
| `flsun_afc` | [DeltaKit AFC](https://github.com/DIEHARDave/deltakit-afc): **experimental, testers wanted.** The full [AFC-Klipper-Add-On](https://github.com/AFCProject/AFC-Klipper-Add-On) for filament changers (BoxTurtle, NightOwl, HTLF, Claymore, QuattroBox, OpenAMS, ViViD, EMU). Pick the unit in `flsun_afc_unit.conf`; AFC switches on once the unit board is plugged in. Needs `deltakit-klipper`. |
| `helixscreen` | [HelixScreen](https://github.com/prestonbrown/helixscreen) in place of FLSun's stock screen (beta), from HelixScreen's own releases. They have no T1 Pro package, so it installs the Centauri Carbon one (`helixscreen-cc1.zip`, built for the same CPU and screen) and sets it up for the T1. After that, HelixScreen updates itself from **Settings > Updates** on the screen. |

### Plugins that depend on each other

| Plugin | Needs | Order |
| --- | --- | --- |
| `deltakit-klipper` | `deltakit-moonraker` | **Install `deltakit-moonraker` first**, or turn both on at the same time: plugins turned on together are installed in the order of the table above, so Moonraker comes first. Turned on alone, `deltakit-klipper` stops with a message and changes nothing. Turning `deltakit-moonraker` off later doesn't break `deltakit-klipper`, because Python 3.13 and the compiler stay. |
| `diehard-pushraker` | `deltakit-moonraker` | **Install `deltakit-moonraker` first**, or turn both on at the same time. Turned on alone, `diehard-pushraker` stops with a message and changes nothing. pushraker runs inside Moonraker, so turning `deltakit-moonraker` off (back to FLSun's Moonraker on Python 3.7) means turning `diehard-pushraker` off first. |

The other plugins don't depend on each other and can be turned on in any order:

- The Updater makes the system fixes (clock, certificates, git) that every plugin needs; the plugins no longer bring their own. Timelapse and pushraker use the printer's camera, and the Screen webcam that `deltakit-remotescreen` adds is listed after it.
- `flsun_theme` gives Fluidd an FLSUN theme preset when `fluidd` is installed, before or after the theme, and puts it back after each Fluidd update.
- `flsun_macros` works with FLSun's Klipper and with `deltakit-klipper`, which uses an upstream version of its pause-at-layer macros automatically.
- `deltakit-remotescreen` is for FLSun's stock screen only. Installing `helixscreen` turns it off and turns on HelixScreen's own screen sharing instead (once: turned off on the screen later, it stays off). Removing `helixscreen` turns `deltakit-remotescreen` back on.

### HelixScreen on the T1 Pro uses the Centauri Carbon build

HelixScreen doesn't publish a build for the T1 Pro, and its developer has said there won't be a build for each board. The `helixscreen` plugin installs the official build for the **Elegoo Centauri Carbon (CC1)** instead, `helixscreen-cc1.zip`. That build was made for the CC1, but it runs on the T1 Pro unchanged:

- Both boards have an armv7 Cortex-A7 CPU and a 480x272 screen driven through the framebuffer.
- The CC1 build is fully static, so it doesn't depend on the T1 Pro's old system libraries (Debian 10, glibc 2.28). HelixScreen's Raspberry Pi builds need a newer glibc and don't run here.

HelixScreen recognizes the T1 Pro and uses its `flsun_t1` preset for heaters, fans, the filament sensor, the Bed Level button (`BED_LEVEL_1`) and the enclosure light. Some things the CC1 build gets wrong for the T1 Pro, so DeltaKit Updater's hook (`hooks/helixscreen.py`) fixes them:

- **Settings.** The CC1 package ships the CC1's settings. A new install gets the `flsun_t1` preset and the T1 Pro's display and touch settings instead. The touch controller is mounted sideways and reports the wrong range, so its axes are swapped and mapped explicitly (`input.touch_range` in `config/settings.json`). Your settings are kept on every update.
- **Updates.** HelixScreen updates itself: **Settings > Updates** on the screen. DeltaKit Updater installs the first release and then stays out of the way, so HelixScreen isn't listed in Mainsail's or Fluidd's update manager. Its installer recognizes the T1 Pro and keeps this setup (tested from 1.1.2 to 1.2.0-alpha.6). Earlier versions of DeltaKit Updater turned the in-app updater off with `HELIX_DISABLE_AUTO_UPDATES=1` in `config/helixscreen.env`; that line is now removed. For alpha builds, turn on beta features (tap **Current Version** in **Help & About** 7 times), then pick the **Dev** channel in **Settings > Updates**.
- **Settings location.** As with HelixScreen's own installer, your settings live in `~/printer_data/config/helixscreen/`, where Mainsail and Fluidd can edit them. `~/helixscreen/config/` links to them. Older installs are moved there automatically.
- **Service.** The screen runs in `helixscreen.service`, which is listed in `moonraker.asvc`, so Moonraker (and Mainsail/Fluidd) can stop, start and restart it. Together with the settings location, this lets tools such as the [HelixScreen Layout Editor](https://github.com/DIEHARDave/helixscreen-layout-editor) change the screen without ssh.

What to expect from a build made for another printer:

- HelixScreen's diagnostics and About screen give the platform as `cc1`.
- The CC1 build is tuned for a board with 112 MB of RAM. It is optimized for size, and it draws in 16-bit color.
- Report bugs to HelixScreen if they also happen on a CC1. Report anything specific to the T1 Pro here.
- HelixScreen would keep its cache and state in `/user-resource`, the CC1's data partition, which it creates at the top of the filesystem on these printers. DeltaKit Updater puts the cache in `/var/cache/helixscreen` and the state in `/var/lib/helixscreen`, as on a Raspberry Pi. Only a link, `/user-resource/helixscreen-state`, stays behind, and removing HelixScreen takes it away. The same applies on the S1s and the V400.

Before v1.1.0-beta.10, the T1 Pro ran builds from [DIEHARDave/helixscreen](https://github.com/DIEHARDave/helixscreen/releases) (v1.1.0-beta.8-T1). Updating to a CC1 release keeps your settings.

### HelixScreen on the S1 and S1 Pro: EXPERIMENTAL

**Nobody has run this on an S1 yet.** The S1s have the T1's Linux board with a 1024x600 screen and a Goodix touch controller. DeltaKit Updater tells them apart by FLSun's `product.ini` and does this differently:

- **Release.** It installs the same `helixscreen-cc1.zip`, but only v1.2.0-alpha.6 or newer. Older ones, including the stable 1.1 releases, have no fonts for this screen size. Don't switch to a 1.1 release in **Settings > Updates** either.
- **Settings.** HelixScreen has no S1 preset, so its setup wizard runs at the first start.
- **FLSun's monitor.** On the S1, FLSun's `monitor` service starts the stock screen again whenever it isn't running. A small service, `flsun-screen-hold`, keeps it from doing that while HelixScreen is installed.

You lose what only FLSun's screen app does, such as its update screen. Turning `helixscreen` off brings it back.

**If touch lands in the wrong place**, stop the `helixscreen` service in Mainsail or Fluidd (HelixScreen saves over its settings while it runs), open `helixscreen/settings.json` there, add `"force_calibration": true` to `"input"` (add `"input": {"force_calibration": true}` if it isn't there) and start the service again. HelixScreen then starts with its touch calibration. **If the screen is unusable**, turn `helixscreen` off from Mainsail: `DISABLE_PLUGIN NAME=helixscreen`.

Please [report](https://github.com/DIEHARDave/deltakit-updater/issues/new) how it goes, with `/tmp/helixscreen-launcher.log`.

### HelixScreen on the V400

**Tested on a real V400.** It's set up for FLSun's Speeder Pad image V1.4: a 1024x600 panel with a Goodix touch controller, and KlipperScreen as the screen. Getting the panel to light up on the Speeder Pad's Allwinner display needs two fixes, which DeltaKit Updater applies for you at install and at every boot:

- **Display device tree:** the stock device tree gives pin PD23 to both the backlight (pwm0) and the LCD's RGB24 output (lcd0), so the LCD can't claim its pins and the panel stays dark. DeltaKit Updater patches the device tree in place to drop PD23 from lcd0 (backed up first, to `~/v400-dtb-backup`).
- **Backlight:** HelixScreen's Allwinner backlight backend turns the panel off again whenever it closes `/dev/disp`. The baked `helixscreen.service` hides `/dev/disp` from HelixScreen (`InaccessiblePaths=/dev/disp`), so the backend stays off and the panel keeps the brightness it boots with. (Trade-off: no software brightness control on the V400.)

With both fixes, HelixScreen comes up and stays on across reboots, and its remote screen is reachable from a browser at `http://<printer-ip>:7130`. **Touch works without calibration.**

- **Package:** the same one as on the S1 (`helixscreen-cc1.zip`, from v1.2.0-alpha.6 on, the first with fonts for 1024x600). HelixScreen's setup wizard runs at the first start.
- **KlipperScreen is turned off, not removed.** HelixScreen runs in its own `helixscreen.service`, and `KlipperScreen.service` is disabled while HelixScreen is installed. If something turns KlipperScreen back on, the next DeltaKit Updater run turns it off again. Removing `helixscreen` turns KlipperScreen back on.
- **Wi-Fi:** the Speeder Pad's Wi-Fi is already run by NetworkManager, which HelixScreen's Wi-Fi settings use, so nothing is switched.
- **Touch:** the touch controller reports an 800x480 range on the 1024x600 panel. If touches land in the wrong place, run HelixScreen's touch calibration.
- **Updates:** HelixScreen updates itself from **Settings > Updates**, and stays on the cc1 package: it fetches the package its `release_info.json` names, and leaves DeltaKit's service and KlipperScreen alone. Don't run HelixScreen's own installer on the V400: it takes the Speeder Pad for a 32-bit Raspberry Pi and installs its untested `pi32` package and service. DeltaKit Updater puts its own service back at its next run and logs a warning; turning `helixscreen` off and on again goes back to cc1, with your settings.

Try it with SSH working first. If the screen stays blank, `DISABLE_PLUGIN NAME=helixscreen`, or a [recovery stick](#recovery-from-a-usb-stick) with `helixscreen: no`, brings KlipperScreen back.

### OrcaSlicer profile

An OrcaSlicer printer profile for the T1 Pro set up for these plugins: **https://cloud.orcaslicer.com/b/4a1e3c1b305c**

Its start and end G-code call `PRINT_START` and `PRINT_END` from `flsun_macros`, so turn that plugin on before printing with it. It also reports layers (`SET_PRINT_STATS_INFO`), which pause at layer and DeltaKit Klipper's power loss recovery use, and takes timelapse frames for `deltakit-timelapse`.

To ask for another plugin, [open a plugin request](https://github.com/DIEHARDave/deltakit-updater/issues/new?template=plugin_request.yml). Plugin authors: see [docs/adding-plugins.md](docs/adding-plugins.md).

## Install

SSH into the printer as `pi` (the default password is `1`), then:

```sh
sudo ntpdate -u -b time.google.com
curl -fsSL --cacert /etc/ssl/certs/ca-certificates.crt https://raw.githubusercontent.com/DIEHARDave/deltakit-updater/main/prepare.sh | bash
cd ~
git clone https://github.com/DIEHARDave/deltakit-updater.git
~/deltakit-updater/install.sh
```

The first two commands set the clock and repair certificates and git so that `git clone` works. Don't use `timedatectl set-ntp true`: on this image it stops the time service rather than starting it.

The installer restarts Moonraker, and Klipper too unless a print is running (Klipper has to restart to load the plugin macros). Run it again after a FLSun firmware update.

**On the V400**, skip the first two commands. If you can't SSH in — a used pad whose password you don't have, or SSH turned off — [enable SSH first](#if-you-cant-ssh-into-the-speeder-pad). The installer also installs DeltaKit Moonraker, which takes an hour or more and asks for `pi`'s password more than once. To run it unattended, with the password on FLSun's V1.4 image (`flsun_123`, from FLSun's own reset script; older images use `flsun`):

```sh
cd ~
git clone https://github.com/DIEHARDave/deltakit-updater.git
printf '#!/bin/sh
echo flsun_123
' > ~/.pw && chmod 700 ~/.pw
SUDO_ASKPASS=~/.pw nohup ~/deltakit-updater/install.sh > ~/klipper_logs/deltakit-updater-install.log 2>&1 &
tail -f ~/klipper_logs/deltakit-updater-install.log
```

When the log ends with `Done.`, press Ctrl+C and remove the password file with `rm ~/.pw`.

## Use

The easiest way is the **PLUGINS** macro (a button in Mainsail's and Fluidd's Macros panel, or type `PLUGINS` in the console). It opens a window with one row per plugin:

- The left button installs or removes the plugin. It's green when the plugin is installed.
- The right button, **Update: On/Off**, shows the plugin in the update manager or leaves it out. With Off, the plugin stays installed as it is and isn't updated.

A click turns the button orange, meaning changed but not saved yet. Clicking it again undoes the change. **Save** applies all the changes at once, after any running print. **Close** throws them away.

The same can be done from the console:

```
LIST_PLUGINS
ENABLE_PLUGIN NAME=deltakit-timelapse
DISABLE_PLUGIN NAME=deltakit-timelapse
```

The macros set the plugin to `yes` or `no` in **deltakit_plugins.cfg**, which you can also edit directly in the config files:

```ini
[plugins]
deltakit-timelapse: yes
deltakit-remotescreen: no

[updates]
deltakit-timelapse: yes
deltakit-remotescreen: yes
```

`[updates]` is what the window's Update buttons set. With `no`, the plugin's update manager entry is left out, or commented out with `#` if the plugin's own installer added it. With `yes`, the entry goes back as it was. Moonraker restarts after either change so the update manager sees it.

When the file changes, the printer installs or removes plugins within a few seconds. If a print is running, it waits until the print finishes, because installers restart Klipper or the screen. Progress is logged in **logs/deltakit-updater.log**. Plugins that were installed before DeltaKit Updater are detected and start as `yes`. Each `type: web` plugin also gets a section, such as `[helixscreen]`, with its release `channel` (`stable` or `beta`). For HelixScreen, the channel only picks the first install; after that it updates itself.

Installed plugins, DeltaKit Updater itself and Mainsail show up in the update manager (**Machine** page in Mainsail, **Settings → Software Updates** in Fluidd), where you update them as usual. When DeltaKit Updater updates and the list has new plugins, they're added to `deltakit_plugins.cfg` set to `no`.

### Update all

**Update all components** in Mainsail (**Update all** in Fluidd) installs every update **except the System packages**. To update those, use the System row's own button. Repos that can't be updated are skipped with the reason, such as local changes, instead of ending the whole run. DeltaKit Updater, Klipper and Moonraker go last, and Moonraker restarts once at the end.

The same works from the console:

```
UPDATE_ALL           install every update, progress shows in the console
UPDATE_ALL CHECK=1   only list the available updates
```

`UPDATE_ALL` checks for updates first, then works like the button. Nothing on the T1 needs a reboot after an update; the services restart by themselves. This needs upstream Moonraker ([DeltaKit Moonraker](https://github.com/DIEHARDave/deltakit-moonraker)). With FLSun's own Moonraker, the button works as before and `UPDATE_ALL` says it's not supported.

**You don't need to install the System updates.** With `deltakit-moonraker`, the update manager also lists about 170 **System** packages: Debian 10's last security and bug-fix updates. The printer and the plugins work the same without them, so leaving them is fine. They're also safe to install while the printer is idle; DeltaKit Moonraker holds back FLSun's own camera libraries, so three of them may stay listed. To hide the list, add `enable_system_updates: False` under `[update_manager]` in `moonraker.conf`. See [DeltaKit Moonraker's notes](https://github.com/DIEHARDave/deltakit-moonraker#system-packages).

<img src="docs/update-manager.png" alt="Mainsail's Update Manager on a T1 Pro listing flsun_notify, flsun_remote_screen, flsun_timelapse, flsun_updater, Mainsail and the system packages, all up to date" width="600">

### Mainsail or Fluidd on port 80

With the `fluidd` plugin installed, one web interface is at `http://<printer-ip>` (port 80) and the other at `http://<printer-ip>:81`. Mainsail has port 80 at first. To change it, run in the console:

```
WEB                    swap Mainsail and Fluidd
WEB DEFAULT=fluidd     put Fluidd on port 80 (DEFAULT=mainsail puts Mainsail back)
```

WEB opens a window that says which interface goes where; **OK** makes the change, **Cancel** leaves it. A few seconds after OK, reload the page with a hard refresh (**Ctrl+F5** on Windows and Linux, **Cmd+Shift+R** on a Mac), since a normal refresh may show the old interface from the browser's cache.

The choice is saved as `port_80` in the `[web]` section of `deltakit_plugins.cfg`, so you can also set it there. It stays after reboots and updates. Removing the `fluidd` plugin gives port 80 back to Mainsail.

From SSH, `~/deltakit-updater/deltakit_updater.py list` shows the plugins, and `sudo ~/deltakit-updater/deltakit_updater.py run` applies `deltakit_plugins.cfg` and runs the repairs.

## The install log on the screen

On the T1 Pro and the regular T1, the long installs show their progress on the printer's touchscreen: DeltaKit Moonraker and DeltaKit Klipper (installed or removed), and the Updater's own install from `install.sh`. While the log is up, the touchscreen (FLSun's or HelixScreen) is stopped and can't be used. When the install ends, the screen says **Done** (or that something went wrong) and comes back by itself after a few seconds. The same lines are in `logs/deltakit-updater.log`.

To turn it off, set `log: no` in the `[screen]` section of `deltakit_plugins.cfg`. It isn't shown on the V400 or the S1s, or while FLSun's `monitor.service` is running, because that service would start the screen again over the log.

## The upgrade status page on the screen

On the T1 Pro and the regular T1, DeltaKit's upgrades show a status page on the touchscreen while they run: [DeltaKit Klipper](https://github.com/DIEHARDave/deltakit-klipper)'s mainboard firmware update and its switch between FLSun's Klipper and DeltaKit Klipper. The page always shows:

- at the top, what is being upgraded and where it stands: **IN PROGRESS**, **WAITING**, **ACTION NEEDED**, **DONE** or **STOPPED**;
- which Klipper the printer runs and which firmware its mainboard has, **DeltaKit** or **FLSun stock**;
- the step, its progress bar, what you need to do at the printer, and the newest lines of the step's output.

While a step runs, and while the printer waits for you to switch it off and on, the page stays up and the touchscreen can't be used. Between steps (for example while the update waits for an answer over SSH), tap the screen to get the printer's screen back. Until the update is finished or rolled back, the page comes back at every start, so a half-done update is never hidden. In normal use nothing extra is shown.

The page isn't shown on the V400 or the S1s, or while FLSun's `monitor.service` is running.

## Your own settings

Put your own Moonraker settings in **`user.moonraker.conf`**, in the same folder as `moonraker.conf` (Mainsail: **Machine**, Fluidd: **Configuration**). That's the place for Spoolman, extra CORS domains, update entries you add yourself, and anything else DeltaKit and FLSun don't ship. Updates and plugin installs never change it.

```ini
[spoolman]
server: http://192.168.1.50:7912
```

`moonraker.conf` includes `user.moonraker.conf` on its last line, so what you set there wins over `moonraker.conf` and the plugins' files. A section can be in both files: name only the options you change. A list option, such as `cors_domains` or `trusted_clients`, replaces the whole list, so copy all of its lines and add yours. Restart Moonraker after a change.

`moonraker.conf` keeps only what FLSun ships, what DeltaKit adds and the plugins' `[include]` lines. At each run the Updater moves anything else out of it into `user.moonraker.conf`, so a setting added to `moonraker.conf` by hand ends up there too. It moves only while no print is running, keeps `moonraker.conf` as it was before the first move in `moonraker.conf.before-user-conf`, and leaves Moonraker with the same settings it had: an option set in both files keeps the value that counted. Sections a plugin's installer writes, such as `[pushraker]` or HelixScreen's `[helix_print]`, stay in `moonraker.conf`, so the plugin's uninstaller still finds them: the Updater notes which sections each installer it runs adds, and leaves those alone.

`printer.cfg` stays as FLSun shipped it too. While DeltaKit Klipper runs upstream Klipper, the plugins' `[include]` lines are in **`deltakit_plugin_includes.cfg`**, which the Updater and the plugins' installers write. The Updater moves lines an installer put in `printer.cfg` there while no print is running, and keeps `printer.cfg` as it was before the first move in `printer.cfg.before-plugin-includes`. Includes of your own stay where they are and still work. After `switch_klipper.sh stock`, FLSun's Klipper loads `printer.cfg` without the plugins. If you remove DeltaKit Klipper, the Updater puts the lines back in `printer.cfg`.

For Klipper with DeltaKit Klipper, your own changes go in `printer_upstream.cfg`, below its `[include]` lines; the printer's own files under `flsun_klipper/` are replaced by updates. Some plugins have their own file for your settings, such as `lanetag_klipper_user.cfg`.

## Recovery from a USB stick

If a plugin leaves the printer unreachable, for example with no Wi-Fi, a USB stick can turn it off without a network:

1. Download [recovery/deltakit_recovery.cfg](recovery/deltakit_recovery.cfg) and copy it to the top folder of a FAT32 USB stick, keeping its name. (`flsun_recovery.cfg`, its name before the DeltaKit rename, works too.)
2. Set the plugins to turn off to `no`. It turns off HelixScreen as it comes, which brings FLSun's stock screen back, along with its Wi-Fi setup. `all: no` turns off every plugin.

   ```ini
   [plugins]
   helixscreen: no
   ```

3. Plug the stick into the printer and turn it on, or plug it in while the printer is on.

On the V400, FLSun's own rule mounts the stick at `~/gcode_files/USB-Disk`. A udev rule that DeltaKit Updater adds (`/etc/udev/rules.d/99-flsun-updater-usb.rules`) starts the check, which waits up to 30 seconds for that mount. This hasn't been tried on a V400 yet.

The plugins are removed as if you had set them to `no` in `deltakit_plugins.cfg`, after any running print. The file is then renamed `deltakit_recovery.done.cfg`, so it isn't applied again while the stick stays in, and `deltakit_recovery.log` on the stick shows what happened. A recovery file only turns plugins off; turn them back on as usual once the printer is reachable.

### Restoring a Klipper backup

The same file can put back a backup of Klipper, for example FLSun's stock Klipper after an upgrade that went wrong. Copy the backup into a folder named `deltakit_restore` on the stick (`flsun_restore` next to a `flsun_recovery.cfg`), and add a `[restore]` section naming it:

```ini
[restore]
klipper: klipper_stock
```

```
deltakit_recovery.cfg
deltakit_restore/klipper_stock.tar.gz
deltakit_restore/klipper_stock.tar.gz.sha256
```

The backup is a `tar` archive made from `/`, with its SHA-256 beside it. After any running print, the printer checks the backup against its `.sha256`, then stops Klipper. It renames the files that the backup replaces to `<name>.pre_restore-<date>` (it doesn't delete them), unpacks the backup and restarts Klipper. Only Klipper's own files can be restored: Klipper and its Python environment, the printer config, `klipper.service` and the few files FLSun's Klipper keeps in `/home/pi`. The printer refuses a backup that holds anything else.

If [DeltaKit Klipper](https://github.com/DIEHARDave/deltakit-klipper) runs upstream Klipper and the backup includes FLSun's Klipper (`/home/pi/klipper`), the klipper service is switched back to FLSun's Klipper too; DeltaKit Klipper's switch is kept beside it as `*.pre_restore-<date>`. If the mainboard has been flashed with newer firmware, which FLSun's Klipper can't talk to, the service stays on upstream Klipper and the log says so.

This restores the printer's computer only. If the printer's mainboard firmware was also changed, it has to be put back too, or Klipper can't connect to the mainboard.

This works on printers whose DeltaKit Updater already has it, so update DeltaKit Updater before you need it.

## How it works

- `deltakit-updater.service` runs `deltakit_updater.py run` as root at boot, after the clock is set. It also runs when `deltakit_plugins.cfg` changes (`deltakit-updater.path`) and when Moonraker updates DeltaKit Updater.
- **`git_repo` plugins** are cloned into `path` as `pi`. If the repo has an `install.sh`, it runs; `uninstall.sh` runs on removal. FLSun's image asks `pi` for a password for `sudo`, so the updater allows passwordless `sudo` for `pi` only while those scripts run, and removes the rule afterwards.
- **`type: web` plugins** are unpacked from the release zip named by `asset_name`. Updates from the update manager are downloaded by DeltaKit Updater's Moonraker component (`moonraker/deltakit.py`, section `[deltakit]`) and installed as root by `deltakit-updater-web.service`. A plugin can have a hook in `hooks/` for anything else; HelixScreen's switches the screen's boot script and restarts the screen.
- `moonraker.conf` includes `user.moonraker.conf` last ([Your own settings](#your-own-settings)). Each run moves that include back to the last line if an installer appended below it, and moves settings that DeltaKit and FLSun don't ship into it.
- Installed plugins' entries are copied into `deltakit-updater-plugins.conf`, which `moonraker.conf` includes. An entry that the plugin's own installer already added isn't copied, because Moonraker won't start with a duplicate.
- FLSun's udev rules mount USB sticks under `~/printer_data/gcodes` (`/etc/um`). A drop-in for those mount units starts `deltakit-updater-usb.service` once a stick is mounted, at boot or later. It runs the same `deltakit_updater.py run`, which first looks for `deltakit_recovery.cfg` on each mounted stick.
- The macros (`klipper/deltakit-updater-macros.cfg`, included from `deltakit_plugin_includes.cfg`, or from `printer.cfg` on FLSun's Klipper) call Moonraker remote methods in the same component. Replies appear in the console, without needing Klipper's `[respond]`.
- The upgrade status page is `screen_status.py`. An upgrade writes its page to `/run/deltakit-screen/status.json` and starts `deltakit-screen.service`, which draws it on the framebuffer and stops the screen app meanwhile. An unfinished upgrade leaves a hook in `/etc/deltakit-screen.d/`, which `deltakit-screen-boot.service` runs at every start to put its page back.

Plugin installers run with full `sudo` rights, so every plugin is reviewed before it's listed. Updates to a listed plugin reach printers without another review, so only list repos whose maintainers you trust.

## Names from before DeltaKit

Until v0.11.0 the Updater was FLSUN_Updater on the printer too. Its first run after the update to v0.11.0 moves it to the DeltaKit names, without reinstalling anything:

| Before | Now |
| --- | --- |
| `~/FLSUN_Updater` | `~/deltakit-updater` (a link is left at the old path) |
| `flsun_updater.py` | `deltakit_updater.py` (the old name still starts it) |
| `flsun_plugins.cfg` | `deltakit_plugins.cfg` (the old file keeps a note pointing there) |
| `flsun_updater.conf`, `flsun_updater_plugins.conf` | `deltakit-updater.conf`, `deltakit-updater-plugins.conf` |
| `[update_manager flsun_updater]` | `[update_manager deltakit-updater]` |
| `flsun_updater.service`, `.path`, `_web`, `_usb` | `deltakit-updater.service`, `.path`, `-web`, `-usb` (`flsun_updater` still answers) |
| Moonraker component `[flsun_plugins]` | `[deltakit]`; the `/server/flsun_plugins/` endpoints still answer |
| `flsun_updater_macros.cfg` | `deltakit-updater-macros.cfg` (same macros) |
| `logs/flsun_updater.log` | `logs/deltakit-updater.log` |
| `flsun_recovery.cfg`, `flsun_restore` | `deltakit_recovery.cfg`, `deltakit_restore` (the old names still work) |

Moonraker restarts once for the move, and Klipper once, after any running print, to load the macros from their new file.

## Uninstall

```sh
~/deltakit-updater/uninstall.sh
rm -rf ~/deltakit-updater
```

Plugins stay installed. Disable them first if you want them removed. The uninstaller restarts Klipper, so don't run it during a print. The boot service that sets the clock stays, because the other plugins use it.

## License

GPL-3.0. See [LICENSE](LICENSE).
