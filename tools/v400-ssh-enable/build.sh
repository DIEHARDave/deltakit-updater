#!/bin/bash
# Builds update.bin from update.sh. update.bin is a gzipped tar holding
# tmpdat/update.sh, which is what FLSun's /sbin/cfgguard expects on a USB stick.
#
# cfgguard de-obfuscates the copied file first with
#   sed -i 's/zzcat/\x00\x00\x00\x00\x00\x00/g'
# before `tar -zxvf`, so the gzip bytes must not contain the literal "zzcat"
# (this build checks). The gz is made name- and time-less (gzip -n, a fixed
# mtime) so the same update.sh always gives the same update.bin.
set -e
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

mkdir -p "$stage/tmpdat"
cp "$here/update.sh" "$stage/tmpdat/update.sh"
chmod 755 "$stage/tmpdat/update.sh"

tar --numeric-owner --owner=0 --group=0 --mtime='2020-01-01 UTC' \
	-C "$stage" -cf - tmpdat/update.sh | gzip -n > "$here/update.bin"

if grep -qa zzcat "$here/update.bin"; then
	echo "ERROR: the gzip output contains 'zzcat'; cfgguard would corrupt it. Change update.sh and rebuild." >&2
	rm -f "$here/update.bin"
	exit 1
fi

echo "built $here/update.bin"
sha256sum "$here/update.bin"
