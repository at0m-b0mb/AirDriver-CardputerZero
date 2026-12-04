#!/usr/bin/env python3
"""Build the kernel reference table the bridge falls back on off-device.

On a Cardputer Zero the bridge reads /lib/modules/$(uname -r)/modules.alias,
which is the authority: it is the table modprobe itself uses. This file exists
for the places that table is not available (the macOS simulator, the test
suite), and it is generated from the very kernel package the stock image pins,
never typed by hand:

    curl -LO https://archive.raspberrypi.com/debian/pool/main/l/linux/\\
linux-image-6.18.39+rpt-rpi-v8_6.18.39-1+rpt1_arm64.deb
    python3 -I tools/gen_kernel_ids.py linux-image-6.18.39+rpt-rpi-v8_*.deb \\
        > bridge/airdriver_cz/data/kernel-6.18.39+rpt-rpi-v8.json

The sha256 of the .deb is recorded so the table can be traced back to the
package the image's own manifest (pi-gen stage0/02-firmware/files/
kernel-packages.sha256) names.

Only modules under drivers/net/wireless are read, and only USB/PCI aliases that
name an exact vendor:product pair: a vendor-wide or class-wide alias says a
driver *might* bind, which is not the same claim.
"""
import hashlib
import io
import json
import lzma
import re
import struct
import sys
import tarfile


def _ar_members(blob: bytes):
    if blob[:8] != b"!<arch>\n":
        raise SystemExit("not a Debian package (ar archive)")
    off = 8
    while off + 60 <= len(blob):
        hdr = blob[off:off + 60]
        name = hdr[:16].decode().strip().rstrip("/")
        size = int(hdr[48:58].decode().strip())
        yield name, blob[off + 60:off + 60 + size]
        off += 60 + size + (size & 1)


def _modinfo(elf: bytes):
    if elf[:4] != b"\x7fELF" or elf[4] != 2:
        return []
    shoff = struct.unpack_from("<Q", elf, 0x28)[0]
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", elf, 0x3A)
    secs = [struct.unpack_from("<IIQQQQ", elf, shoff + i * shentsize) for i in range(shnum)]
    stroff = secs[shstrndx][4]
    for name, _t, _f, _a, off, size in secs:
        end = elf.index(b"\0", stroff + name)
        if elf[stroff + name:end] == b".modinfo":
            return [kv.decode(errors="replace") for kv in elf[off:off + size].split(b"\0") if kv]
    return []


USB = re.compile(r"^alias=usb:v([0-9A-F]{4})p([0-9A-F]{4})")
PCI = re.compile(r"^alias=pci:v0000([0-9A-F]{4})d0000([0-9A-F]{4})")


def main(path: str) -> None:
    blob = open(path, "rb").read()
    data = next(b for n, b in _ar_members(blob) if n.startswith("data.tar"))
    ids: dict[str, set] = {}
    kernel = ""
    modules = 0
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for m in tar:
            mk = re.search(r"/lib/modules/([^/]+)/kernel/drivers/net/wireless/.*/([^/]+)\.ko(\.xz)?$", m.name)
            if not mk or not m.isfile():
                continue
            kernel = mk.group(1)
            raw = tar.extractfile(m).read()
            elf = lzma.decompress(raw) if mk.group(3) else raw
            mod = mk.group(2)
            modules += 1
            for kv in _modinfo(elf):
                hit = USB.match(kv) or PCI.match(kv)
                if hit:
                    ids.setdefault(f"{hit[1]}:{hit[2]}".lower(), set()).add(mod)
    out = {
        "kernel": kernel,
        "source": path.rsplit("/", 1)[-1],
        "sha256": hashlib.sha256(blob).hexdigest(),
        "wireless_modules": modules,
        "ids": {k: sorted(v) for k, v in sorted(ids.items())},
    }
    json.dump(out, sys.stdout, indent=0, sort_keys=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
