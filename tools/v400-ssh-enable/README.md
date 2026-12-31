# V400 SSH-enable

Turns SSH on and sets the DeltaKit default login on an FLSun V400 (Speeder Pad)
you own but can't log into — a used pad whose previous owner changed the
password, or one with SSH switched off. DeltaKit's install needs SSH as `pi`;
this gets you in.

Try FLSun's default passwords for `pi` first: `flsun_123` (V1.4 image), then
`flsun` (older images). You only need this if neither works.

## How it works

FLSun's Speeder Pad image ships `/sbin/cfgguard`, which runs at every boot as
root. If a USB stick holds a file named `update.bin`, cfgguard unpacks it and
runs `tmpdat/update.sh` from it as root, with **no signature check**. `update.bin`
here is a gzipped tar of [`update.sh`](update.sh), which only:

- sets `root` and `pi` to the DeltaKit default password `deltakit`,
- enables `PermitRootLogin` and `PasswordAuthentication` in `sshd_config`,
- enables and restarts `sshd`.

It touches nothing else, and the source is right here to read.

## Use

1. Copy `update.bin` to the top folder of a FAT32 USB stick, named exactly
   `update.bin`.
2. Plug it into the Speeder Pad and power the printer off and on.
3. Wait about a minute. A log is written to the stick and to
   `~/gcode_files/v400_update.log` (readable from Mainsail/Fluidd).
4. `ssh pi@<printer-ip>` — the password is `deltakit` (so is `root`'s).

**Change the password straight away** with `passwd` (and as `root`), especially
before the printer joins a network you don't trust: this sets a known default
and turns on password SSH. Remove the stick when done.

Only for a printer you own.

## Rebuilding

`update.bin` is built from `update.sh` by [`build.sh`](build.sh):

```sh
./build.sh
```

cfgguard de-obfuscates the file with `sed 's/zzcat/.../'` before extracting, so
the gzip bytes must not contain the literal `zzcat`; `build.sh` checks and the
gz is made reproducible (`gzip -n`, a fixed mtime).
