"""Which kernel modules claim a device, and is their firmware on disk?

AirDriver's database answers "what chip is this and which driver is best for
pentesting". This module answers a narrower and more certain question: does
the kernel that is actually running have a driver that will bind to it? The
source is modules.alias, the same table modprobe consults when a device is
plugged in, so the answer is the kernel's own, not anybody's recollection.

Off-device (the simulator, the tests) that table does not exist, and the
answer comes from a reference table generated from the kernel package the
stock Cardputer Zero image pins. It is labelled as such wherever it is used.
"""

from __future__ import annotations

import fnmatch
import json
import os
import platform
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

DATA = Path(__file__).resolve().parent / "data"
REFERENCE_KERNEL = "6.18.39+rpt-rpi-v8"

_MODULE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,56}$")
# Each field is either exactly its width in hex or a lone '*'. A looser class
# like [0-9A-F*]{1,4} reads "p*d*d" as the product field, because d is a hex
# digit, and then a vendor-wide alias looks like a product-specific one.
_USB_ALIAS = re.compile(r"^usb:v([0-9A-F]{4}|\*)p([0-9A-F]{4}|\*)", re.I)
_PCI_ALIAS = re.compile(r"^pci:v([0-9A-F]{8}|\*)d([0-9A-F]{8}|\*)", re.I)


def valid_module(name: str) -> bool:
    return bool(_MODULE_NAME.match(name or ""))


def norm(module: str) -> str:
    return (module or "").replace("-", "_").lower()


_WILD = re.compile(r"[*?\[]")


def _glob(value: str, pattern: str) -> bool:
    """fnmatch, without compiling a regular expression for a pattern that has
    no wildcard in it. A kernel's alias table is some nine thousand patterns,
    nearly all of them plain; compiling each cost fourteen seconds per look at
    one adapter on a Cardputer Zero's single small core."""
    if not _WILD.search(pattern):
        return value == pattern
    return fnmatch.fnmatchcase(value, pattern)


def _alias_ids(alias: str) -> Optional[tuple]:
    """(vendor, product) as a device's modalias or an alias pattern spells them."""
    m = _USB_ALIAS.match(alias) or _PCI_ALIAS.match(alias)
    return (m.group(1).upper(), m.group(2).upper()) if m else None


def _cannot_be(want: Optional[str], pattern: str) -> bool:
    """True when a plain (wildcard-free) id pattern names another id."""
    return (want is not None and not _WILD.search(pattern) and len(pattern) == len(want)
            and pattern.upper() != want)


@dataclass
class Claim:
    module: str
    exact: bool          # the alias names this exact vendor:product pair
    wireless: bool       # the module lives under drivers/net/wireless


@dataclass
class KernelTable:
    """The aliases of one kernel, reduced to what this app asks of them."""
    kernel: str
    source: str                       # "modules.alias" | "reference"
    _usb: list = field(default_factory=list)   # (vid_pat, pid_pat, full_pat, module)
    _pci: list = field(default_factory=list)
    _wireless: set = field(default_factory=set)
    _reference: dict = field(default_factory=dict)  # vid:pid -> [modules]

    # -- lookups ------------------------------------------------------------
    def claims_for_id(self, usb_id: str) -> list[Claim]:
        """Modules that claim ``vid:pid``, exact matches first."""
        vid, _, pid = (usb_id or "").lower().partition(":")
        if not (re.fullmatch(r"[0-9a-f]{4}", vid) and re.fullmatch(r"[0-9a-f]{4}", pid)):
            return []
        if self.source == "reference":
            return [Claim(m, True, True) for m in self._reference.get(f"{vid}:{pid}", [])]
        seen: dict[str, Claim] = {}
        V, P = vid.upper(), pid.upper()
        for vpat, ppat, _full, mod in self._usb + self._pci:
            if vpat == "*" and ppat == "*":
                continue  # class-wide (usb-storage and friends): says nothing about this device
            vv = V if len(vpat) <= 4 else V.rjust(8, "0")
            pp = P if len(ppat) <= 4 else P.rjust(8, "0")
            if _glob(vv, vpat.upper()) and _glob(pp, ppat.upper()):
                exact = "*" not in vpat and "*" not in ppat
                prev = seen.get(mod)
                if prev is None or (exact and not prev.exact):
                    seen[mod] = Claim(mod, exact, norm(mod) in self._wireless)
        return sorted(seen.values(), key=lambda c: (not c.exact, not c.wireless, c.module))

    def claims_for_modalias(self, modaliases: Iterable[str]) -> list[Claim]:
        """Exactly what modprobe would match for a plugged-in device."""
        seen: dict[str, Claim] = {}
        for alias in modaliases:
            ids = _alias_ids(alias)
            av, ap = ids if ids else (None, None)
            for vpat, ppat, full, mod in self._usb + self._pci:
                if vpat == "*" and ppat == "*":
                    continue
                # Nearly every alias names one vendor and product outright; an
                # alias for another device is ruled out without matching.
                if _cannot_be(av, vpat) or _cannot_be(ap, ppat):
                    continue
                if _glob(alias, full):
                    exact = "*" not in vpat and "*" not in ppat
                    if mod not in seen or (exact and not seen[mod].exact):
                        seen[mod] = Claim(mod, exact, norm(mod) in self._wireless)
        return sorted(seen.values(), key=lambda c: (not c.exact, not c.wireless, c.module))


def _parse_alias_lines(lines: Iterable[str], table: KernelTable) -> None:
    for line in lines:
        parts = line.split()
        if len(parts) != 3 or parts[0] != "alias":
            continue
        pattern, mod = parts[1], parts[2]
        if not valid_module(mod):
            continue
        m = _USB_ALIAS.match(pattern)
        if m:
            table._usb.append((m.group(1), m.group(2), pattern, mod))
            continue
        m = _PCI_ALIAS.match(pattern)
        if m:
            table._pci.append((m.group(1), m.group(2), pattern, mod))


def _wireless_modules(dep_path: Path) -> set:
    out = set()
    try:
        with open(dep_path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                path = line.split(":", 1)[0]
                if "/net/wireless/" in path:
                    base = os.path.basename(path).split(".ko", 1)[0]
                    out.add(norm(base))
    except OSError:
        pass
    return out


def load(kernel: Optional[str] = None, modules_root: str = "/lib/modules") -> KernelTable:
    """The running kernel's table, or the reference table when there is none."""
    kernel = kernel or platform.release()
    alias = Path(modules_root) / kernel / "modules.alias"
    if alias.is_file():
        table = KernelTable(kernel=kernel, source="modules.alias")
        with open(alias, encoding="utf-8", errors="replace") as fh:
            _parse_alias_lines(fh, table)
        table._wireless = _wireless_modules(Path(modules_root) / kernel / "modules.dep")
        return table
    return load_reference()


def load_reference() -> KernelTable:
    path = DATA / f"kernel-{REFERENCE_KERNEL}.json"
    raw = json.loads(path.read_text())
    table = KernelTable(kernel=raw["kernel"], source="reference")
    table._reference = {k: [m for m in v if valid_module(m)] for k, v in raw["ids"].items()}
    table._wireless = {norm(m) for v in table._reference.values() for m in v}
    return table


# --------------------------------------------------------------------------- #
# live device facts                                                           #
# --------------------------------------------------------------------------- #
def device_modaliases(sysfs_path: str) -> list[str]:
    """The modalias strings of a USB device's interfaces (or a PCI device)."""
    if not sysfs_path:
        return []
    out = []
    own = os.path.join(sysfs_path, "modalias")
    if os.path.isfile(own):
        out.append(own)
    base = os.path.basename(sysfs_path)
    for parent in (sysfs_path, os.path.dirname(sysfs_path)):
        try:
            for name in sorted(os.listdir(parent)):
                if name.startswith(base + ":"):
                    p = os.path.join(parent, name, "modalias")
                    if os.path.isfile(p):
                        out.append(p)
        except OSError:
            continue
    seen, aliases = set(), []
    for p in out:
        try:
            a = open(p, encoding="ascii", errors="replace").read().strip()
        except OSError:
            continue
        if a and a not in seen:
            seen.add(a)
            aliases.append(a)
    return aliases


_BT_IFACE = re.compile(r"icE0isc01ip01", re.I)


def bluetooth_interfaces(sysfs_path: str) -> int:
    """How many of a USB device's interfaces are Bluetooth (class e0, subclass
    01, protocol 01): the other half of a Wi-Fi + Bluetooth combo adapter.

    Read from the interfaces' modalias strings, which never wait on the
    device the way its descriptor files can while a driver is retrying.
    """
    if not sysfs_path:
        return 0
    base = os.path.basename(sysfs_path)
    n = 0
    for parent in (sysfs_path, os.path.dirname(sysfs_path)):
        try:
            names = sorted(os.listdir(parent))
        except OSError:
            continue
        found = 0
        for name in names:
            if not name.startswith(base + ":"):
                continue
            try:
                alias = open(os.path.join(parent, name, "modalias"), encoding="ascii",
                             errors="replace").read()
            except OSError:
                continue
            if _BT_IFACE.search(alias):
                found += 1
        n = max(n, found)
    return n


def kernel_log() -> Optional[str]:
    """The kernel log as the user can read it, or None where it is not
    readable. One read serves every question a snapshot asks of it."""
    rc, log = _run(["dmesg"], timeout=4)
    return log if rc == 0 else None


# The USB host controller of this board (dwc2) says this when a driver cancels
# a request it cannot stop. After it has, the controller no longer reports
# plug changes and, with time, stops passing requests to a device at all; only
# a restart clears it. Measured on a Cardputer Zero, kernel 6.18.
_HOST_FAULT = re.compile(r"\bdwc2\b.*Channel can't be halted")


def host_faults(log: Optional[str]) -> int:
    """How often the USB host controller has logged that fault since boot."""
    if not log:
        return 0
    return sum(1 for line in log.splitlines() if _HOST_FAULT.search(line))


def _run(cmd: list[str], timeout: int = 8) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def module_loaded(module: str, sysfs_root: str = "/sys") -> bool:
    """Is this module in the running kernel (loaded, or built in)?"""
    return valid_module(module) and os.path.isdir(os.path.join(sysfs_root, "module", norm(module)))


def bound_drivers(sysfs_path: str) -> set:
    """The drivers bound to a USB device's interfaces (or to a PCI device) now.

    While a driver's probe is running the kernel already shows it as bound;
    when the probe fails the link goes away. So "module loaded, not bound"
    means the kernel tried and gave up, and "bound, no interface" means it
    is still trying.
    """
    out = set()
    if not sysfs_path:
        return out
    base = os.path.basename(sysfs_path)
    places = [sysfs_path]
    try:
        places += [os.path.join(sysfs_path, n) for n in os.listdir(sysfs_path)
                   if n.startswith(base + ":")]
    except OSError:
        return out
    for place in places:
        link = os.path.join(place, "driver")
        if os.path.islink(link):
            out.add(norm(os.path.basename(os.readlink(link))))
    return out


_PROBE_FAIL = (
    # 6.x: "mt7921u 1-1.3:1.3: probe with driver mt7921u failed with error -110"
    re.compile(r"\b(?P<dev>[0-9][0-9.:-]*): probe with driver (?P<drv>[\w-]+) failed with error (?P<err>-?\d+)"),
    # older: "mt7921u: probe of 1-1.3:1.3 failed with error -110"
    re.compile(r"\b(?P<drv>[\w-]+): probe of (?P<dev>[0-9][0-9.:-]*) failed with error (?P<err>-?\d+)"),
)


def probe_error(sysfs_path: str, module: str, log: Optional[str] = None) -> Optional[int]:
    """The error the kernel's last failed probe of this device by this module
    ended with, from the kernel log, or None if there is none to read.

    Read as the user: on this image the kernel log is readable; where it is
    not, the verdict simply goes without the number.
    """
    if not sysfs_path or not valid_module(module):
        return None
    if log is None:
        rc, log = _run(["dmesg"], timeout=4)
        if rc != 0:
            return None
    dev = os.path.basename(sysfs_path)
    want = norm(module)
    found = None
    for line in log.splitlines():
        if "failed with error" not in line:
            continue
        for pat in _PROBE_FAIL:
            m = pat.search(line)
            if m and norm(m.group("drv")) == want and \
                    (m.group("dev") == dev or m.group("dev").startswith(dev + ":")):
                found = int(m.group("err"))
    return found


_KLINE = re.compile(r"^\[\s*(?P<t>\d+(?:\.\d+)?)\]\s+(?P<drv>[\w-]+) (?P<dev>[0-9][0-9.:-]*): (?P<msg>.*)$")
_TROUBLE = re.compile(r"fail|error|timed out|timeout", re.I)
_ERRNO = re.compile(r"(-\d{1,4})\b")


def _uptime() -> Optional[float]:
    try:
        with open("/proc/uptime") as fh:
            return float(fh.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def probe_trouble(sysfs_path: str, module: str, log: Optional[str] = None,
                  now: Optional[float] = None, window: float = 45.0) -> tuple[int, Optional[int]]:
    """How often, in the last ``window`` seconds, this driver reported a
    failure talking to this device, and the error it gave last.

    A driver that is bound to an adapter with no interface yet is either
    uploading firmware (seconds, silent) or asking a chip that does not answer
    (minutes, a failure line every few seconds). Only the kernel log tells
    them apart.
    """
    if not sysfs_path or not valid_module(module):
        return 0, None
    if log is None:
        rc, log = _run(["dmesg"], timeout=4)
        if rc != 0:
            return 0, None
    if now is None:
        now = _uptime()
    dev = os.path.basename(sysfs_path)
    want = norm(module)
    hits: list[tuple[float, Optional[int]]] = []
    last_t = 0.0
    for line in log.splitlines():
        m = _KLINE.match(line)
        if not m:
            continue
        last_t = float(m.group("t"))
        if norm(m.group("drv")) != want:
            continue
        if not (m.group("dev") == dev or m.group("dev").startswith(dev + ":")):
            continue
        if not _TROUBLE.search(m.group("msg")):
            continue
        e = _ERRNO.findall(m.group("msg"))
        hits.append((last_t, int(e[-1]) if e else None))
    if now is None:
        now = last_t
    recent = [h for h in hits if h[0] >= now - window]
    return len(recent), (recent[-1][1] if recent else None)


FIRMWARE_ROOTS = ("/lib/firmware", "/usr/lib/firmware")
_FW_NAME = re.compile(r"^[A-Za-z0-9_./+-]{1,120}$")


def module_firmware(module: str) -> list[str]:
    """Firmware files the module declares it may request (``modinfo -F firmware``)."""
    if not valid_module(module):
        return []
    rc, out = _run(["modinfo", "-F", "firmware", module])
    if rc != 0:
        return []
    names = []
    for line in out.splitlines():
        line = line.strip()
        if line and _FW_NAME.match(line) and ".." not in line and line not in names:
            names.append(line)
    return names


def firmware_present(name: str, roots: Iterable[str] = FIRMWARE_ROOTS) -> bool:
    if not _FW_NAME.match(name or "") or ".." in name:
        return False
    for root in roots:
        for suffix in ("", ".xz", ".zst"):
            if os.path.isfile(os.path.join(root, name + suffix)):
                return True
    return False


@dataclass
class Firmware:
    wanted: list = field(default_factory=list)
    present: list = field(default_factory=list)

    @property
    def missing(self) -> list:
        return [w for w in self.wanted if w not in self.present]

    @property
    def state(self) -> str:
        """none (declares nothing) | ok | partial | missing | unknown"""
        if not self.wanted:
            return "none"
        if len(self.present) == len(self.wanted):
            return "ok"
        return "partial" if self.present else "missing"


def firmware_for(module: str, roots: Iterable[str] = FIRMWARE_ROOTS) -> Firmware:
    wanted = module_firmware(module)
    return Firmware(wanted=wanted, present=[w for w in wanted if firmware_present(w, roots)])
