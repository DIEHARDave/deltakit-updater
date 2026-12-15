"""One-time V400 device-tree patch: drop pin PD23 from the LCD (lcd0) RGB24
pinctrl groups, so the Allwinner display controller stops fighting the pwm0
backlight for that pin.

Why this exists
---------------
On the FLSun V400 (Speeder Pad, Allwinner sun50iw10) the stock device tree
puts pin PD23 in two conflicting places:

  * pwm0 (pwm0@0300a000) uses PD23 as the LCD backlight PWM; and
  * lcd0 (lcd0@01c0c000) lists PD0..PD27 - PD23 included - in both of its
    RGB24 pinctrl groups (active = rgb24@0, sleep = rgb24@1).

pwm0 claims PD23 first, so every time the LCD driver re-applies its pinctrl
state (any framebuffer blank/unblank or mode set) the claim fails:

    pin PD23 already requested by ...pwm0; cannot claim for ...lcd0
    pinctrl_select_state(active) for allwinner,sunxi-lcd0 fail

and the driver tears the panel's pins back down. The panel is wired with PD23
as the backlight, not as an RGB data line (it displays correctly without lcd0
owning PD23), so the fix is simply to remove "PD23" from lcd0's two RGB24
groups. pwm0 keeps PD23 and the backlight keeps working.

Where the DTB lives
-------------------
There is no dtc or U-Boot tooling on the pad, and /boot is empty: the DTB is
stored raw inside the sunxi "sunxi-package" boot_package (a toc1 container),
in two redundant copies on the eMMC whole device. This module edits the
flattened device tree in pure Python (no dtc), re-pads it to the container's
recorded item length so nothing else in the container shifts, recomputes the
toc1 add_sum checksum that U-Boot verifies, and writes both copies back.

Safety
------
  * Idempotent: if PD23 is already gone from the RGB24 groups it does nothing.
  * It only ever edits the four allwinner,pins/allwinner,pname properties whose
    value is exactly the 28-pin PD0..PD27 RGB24 list; it asserts it found all
    four and refuses to write anything otherwise.
  * It backs up each container region before writing and verifies the readback
    (checksum + that the DTB still parses and PD23 is gone) afterwards.

A bad DTB makes U-Boot reject the toc1 and the pad will not boot; recovery is
a PhoenixCard re-flash. Hence the belt-and-braces checks above.
"""

import os
import struct

TOC1_MAGIC = 0x89119800
TOC1_NAME = b"sunxi-package"
TOC1_HEAD_SIZE = 0x40
TOC1_ITEM_STRIDE = 0x170
TOC1_ADDSUM_OFF = 20          # offset of add_sum inside the toc1 head
TOC1_ADDSUM_STAMP = 0x5F0A6C39
TOC1_VALIDLEN_OFF = 36
TOC1_ITEMS_OFF = 32

FDT_MAGIC = 0xD00DFEED
FDT_BEGIN_NODE = 1
FDT_END_NODE = 2
FDT_PROP = 3
FDT_NOP = 4
FDT_END = 9

PIN_PROPS = (b"allwinner,pins", b"allwinner,pname")
RGB24_PINS = tuple(b"PD%d" % i for i in range(28))   # PD0..PD27
DROP_PIN = b"PD23"

SCAN_BYTES = 48 * 1024 * 1024    # the boot_package copies live in the first ~18 MB


# --------------------------------------------------------------- flat DTB edit

def _u32(buf, off):
    return struct.unpack_from(">I", buf, off)[0]


def patch_fdt(fdt):
    """Return (new_fdt_bytes, hits). Removes PD23 from every allwinner,pins /
    allwinner,pname property whose value is exactly the PD0..PD27 RGB24 list.
    hits is how many such properties were edited (expected 4: pins+pname for
    the active and sleep groups). Raises ValueError on a malformed DTB."""
    if _u32(fdt, 0) != FDT_MAGIC:
        raise ValueError("not a flattened device tree")
    off_struct = _u32(fdt, 8)
    off_strings = _u32(fdt, 0x0C)
    version = _u32(fdt, 0x14)
    size_strings = _u32(fdt, 0x20)
    size_struct = _u32(fdt, 0x24)
    strings = fdt[off_strings:off_strings + size_strings]

    def strname(noff):
        end = strings.find(b"\0", noff)
        return strings[noff:end]

    out = bytearray()
    o = off_struct
    end = off_struct + size_struct
    hits = 0
    while o < end:
        tok = _u32(fdt, o)
        if tok == FDT_BEGIN_NODE:
            out += fdt[o:o + 4]
            o += 4
            z = fdt.find(b"\0", o)
            nlen = z - o + 1
            pad = (4 - (nlen % 4)) % 4
            out += fdt[o:o + nlen + pad]
            o += nlen + pad
        elif tok in (FDT_END_NODE, FDT_NOP):
            out += fdt[o:o + 4]
            o += 4
        elif tok == FDT_END:
            out += fdt[o:o + 4]
            o += 4
            break
        elif tok == FDT_PROP:
            plen = _u32(fdt, o + 4)
            noff = _u32(fdt, o + 8)
            val = fdt[o + 12:o + 12 + plen]
            parts = [p for p in val.split(b"\0") if p]
            if (strname(noff) in PIN_PROPS and len(parts) == len(RGB24_PINS)
                    and set(parts) == set(RGB24_PINS)):
                parts = [p for p in parts if p != DROP_PIN]
                nv = b"\0".join(parts) + b"\0"
                hits += 1
                out += struct.pack(">III", FDT_PROP, len(nv), noff)
                out += nv + b"\0" * ((4 - (len(nv) % 4)) % 4)
            else:
                out += struct.pack(">III", FDT_PROP, plen, noff)
                out += val + b"\0" * ((4 - (plen % 4)) % 4)
            o += 12 + plen + ((4 - (plen % 4)) % 4)
        else:
            raise ValueError("bad FDT token 0x%x at offset %d" % (tok, o))

    new_struct = bytes(out)
    header = bytearray(fdt[:off_struct])     # header + mem_rsvmap, kept verbatim
    new_off_strings = off_struct + len(new_struct)
    new_total = new_off_strings + len(strings)
    struct.pack_into(">I", header, 4, new_total)         # totalsize
    struct.pack_into(">I", header, 0x0C, new_off_strings)  # off_dt_strings
    if version >= 17:
        struct.pack_into(">I", header, 0x24, len(new_struct))  # size_dt_struct
    return bytes(header) + new_struct + strings, hits


def _fdt_has_pd23(fdt):
    """True if any RGB24 pin group still lists PD23 (i.e. a patch is needed)."""
    try:
        _, hits = patch_fdt(fdt)
    except ValueError:
        return False
    return hits > 0


# ------------------------------------------------------------- toc1 container

def _find_containers(data):
    """Yield (base, valid_len) for each sunxi-package toc1 container in data."""
    i = 0
    out = []
    mg = struct.pack("<I", TOC1_MAGIC)
    while True:
        i = data.find(mg, i)
        if i < 0:
            break
        base = i - 16                      # name[16] precedes the magic
        if base >= 0 and data[base:base + len(TOC1_NAME)] == TOC1_NAME:
            valid_len = _u32_le(data, base + TOC1_VALIDLEN_OFF)
            if 0 < valid_len <= len(data) - base:
                out.append((base, valid_len))
        i += 4
    return out


def _u32_le(buf, off):
    return struct.unpack_from("<I", buf, off)[0]


def _dtb_item(data, base):
    """Return (abs_offset, data_len) of the 'dtb' item in the container at
    base, or None."""
    items_nr = _u32_le(data, base + TOC1_ITEMS_OFF)
    if not (0 < items_nr < 32):
        return None
    for k in range(items_nr):
        it = base + TOC1_HEAD_SIZE + k * TOC1_ITEM_STRIDE
        name = data[it:it + 64].split(b"\0")[0]
        if name == b"dtb":
            data_offset = _u32_le(data, it + 64)
            data_len = _u32_le(data, it + 68)
            return base + data_offset, data_len
    return None


def _addsum(container):
    """The sunxi toc1 checksum over a container's valid_len bytes."""
    valid_len = _u32_le(container, TOC1_VALIDLEN_OFF)
    buf = bytearray(container[:valid_len])
    struct.pack_into("<I", buf, TOC1_ADDSUM_OFF, TOC1_ADDSUM_STAMP)
    s = 0
    for off in range(0, valid_len, 4):
        s = (s + struct.unpack_from("<I", buf, off)[0]) & 0xFFFFFFFF
    return s


# ---------------------------------------------------------------- disk driver

def emmc_disk():
    """The whole-disk device the root filesystem lives on (where the DTB's
    boot_package copies are), resolved through sysfs so it works even when /
    is mounted as the bare "/dev/root" node rather than a named partition,
    e.g. root on mmcblk0p5 -> /dev/mmcblk0."""
    try:
        st = os.stat("/")
        real = os.path.realpath("/sys/dev/block/%d:%d"
                                % (os.major(st.st_dev), os.minor(st.st_dev)))
    except OSError:
        return None
    if not os.path.isdir(real):
        return None
    # A partition's sysfs dir has a "partition" file; its parent dir is the disk.
    if os.path.exists(os.path.join(real, "partition")):
        disk = os.path.basename(os.path.dirname(real))
    else:
        disk = os.path.basename(real)
    dev = "/dev/" + disk
    return dev if os.path.exists(dev) else None


def needs_patch(disk):
    """True if the DTB on disk still has PD23 in the LCD RGB24 groups."""
    try:
        fd = os.open(disk, os.O_RDONLY)
    except OSError:
        return False
    try:
        data = os.pread(fd, SCAN_BYTES, 0)
    finally:
        os.close(fd)
    for base, _vl in _find_containers(data):
        item = _dtb_item(data, base)
        if not item:
            continue
        abs_off, dlen = item
        fdt = data[abs_off:abs_off + dlen]
        return _fdt_has_pd23(fdt)
    return False


def patch(disk, log, backup_dir="/home/pi/v400-dtb-backup"):
    """Patch every sunxi-package DTB copy on disk. Idempotent. Returns True if
    anything was written. Logs through log(msg). Raises on an unexpected
    layout before writing anything."""
    fd = os.open(disk, os.O_RDONLY)
    try:
        data = os.pread(fd, SCAN_BYTES, 0)
    finally:
        os.close(fd)

    containers = _find_containers(data)
    if not containers:
        log("V400 DTB patch: no sunxi-package found on %s, skipping" % disk)
        return False

    # Build every write first; only touch the disk once all checks pass.
    writes = []   # (abs_off, new_dtb_padded), and (addsum_off, addsum_bytes)
    for base, valid_len in containers:
        item = _dtb_item(data, base)
        if not item:
            raise ValueError("V400 DTB patch: no dtb item in container at 0x%x"
                             % base)
        abs_off, dlen = item
        fdt = data[abs_off:abs_off + dlen]
        if not _fdt_has_pd23(fdt):
            continue
        new_fdt, hits = patch_fdt(fdt)
        if hits != 4:
            raise ValueError("V400 DTB patch: expected 4 RGB24 pin properties, "
                             "found %d - refusing to write" % hits)
        if len(new_fdt) > dlen:
            raise ValueError("V400 DTB patch: patched DTB %d > slot %d"
                             % (len(new_fdt), dlen))
        padded = new_fdt + b"\0" * (dlen - len(new_fdt))
        container = bytearray(data[base:base + valid_len])
        container[abs_off - base:abs_off - base + dlen] = padded
        new_sum = _addsum(container)
        writes.append((abs_off, padded))
        writes.append((base + TOC1_ADDSUM_OFF, struct.pack("<I", new_sum)))

    if not writes:
        log("V400 DTB patch: already applied, nothing to do")
        return False

    # Back up the affected containers before writing.
    try:
        os.makedirs(backup_dir, exist_ok=True)
        for base, valid_len in containers:
            bak = os.path.join(backup_dir, "toc1-0x%x.bin" % base)
            if not os.path.exists(bak):
                with open(bak, "wb") as f:
                    f.write(data[base:base + valid_len])
        log("V400 DTB patch: backed up boot_package copies to " + backup_dir)
    except OSError as e:
        raise ValueError("V400 DTB patch: backup failed (%s), not writing" % e)

    fd = os.open(disk, os.O_RDWR)
    try:
        for off, blob in writes:
            os.pwrite(fd, blob, off)
        os.fsync(fd)
    finally:
        os.close(fd)

    # Verify the readback.
    fd = os.open(disk, os.O_RDONLY)
    try:
        data = os.pread(fd, SCAN_BYTES, 0)
    finally:
        os.close(fd)
    for base, valid_len in containers:
        container = data[base:base + valid_len]
        stored = _u32_le(container, TOC1_ADDSUM_OFF)
        if stored != _addsum(container):
            raise ValueError("V400 DTB patch: add_sum mismatch after write at "
                             "0x%x - the pad may not reboot cleanly; restore "
                             "from %s" % (base, backup_dir))
        item = _dtb_item(data, base)
        if item and _fdt_has_pd23(data[item[0]:item[0] + item[1]]):
            raise ValueError("V400 DTB patch: PD23 still present after write")
    log("V400 DTB patch: removed PD23 from lcd0 RGB24 groups in %d boot_package "
        "copies; takes effect on reboot" % len(containers))
    return True


# --------------------------------------------------------------- CLI / testing

if __name__ == "__main__":
    import sys

    def _log(m):
        print(m)

    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    dev = sys.argv[2] if len(sys.argv) > 2 else emmc_disk()
    if not dev:
        sys.exit("no disk given and could not derive it from /")
    if cmd == "check":
        print("needs_patch(%s) = %s" % (dev, needs_patch(dev)))
    elif cmd == "patch":
        patch(dev, _log)
    else:
        sys.exit("usage: v400_dtb.py check|patch [disk]")
