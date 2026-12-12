"""What the Cardputer Zero itself can do right now.

Every fact here is read from the running system. Where a fact cannot be read
it is reported as unknown rather than filled in, because the device page is
where a person decides whether to start a two-hour build on battery.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import socket
from dataclasses import asdict, dataclass, field
from typing import Optional

from airdriver.core import detector

#: An out-of-tree Realtek build runs one compiler at a time on a machine this
#: size (morrownr's dkms-make.sh drops to -j1 below 700 MB), and one cc1 on the
#: big hal files peaks at a few hundred MB while the launcher and this panel
#: keep running. Below this much memory plus swap the build is a gamble.
BUILD_MEMORY_FLOOR_MB = 1024
#: Source tree, objects, the DKMS copy and apt's downloads, with headroom.
BUILD_DISK_FLOOR_MB = 1024


@dataclass
class Onboard:
    name: str
    driver: str
    bus: str
    up: bool


@dataclass
class Device:
    model: str = "unknown"
    is_cardputer_zero: bool = False
    arch: str = ""
    kernel: str = ""
    distro: str = ""
    headers: bool = False
    build_tools: bool = False          # gcc + make
    dkms: bool = False
    git: bool = False
    iw: bool = False
    aircrack: bool = False             # airmon-ng + aireplay-ng
    nmcli: bool = False
    internet: Optional[bool] = None
    mem_total_mb: Optional[int] = None
    mem_avail_mb: Optional[int] = None
    swap_total_mb: Optional[int] = None
    disk_free_mb: Optional[int] = None
    onboard: list = field(default_factory=list)   # [Onboard]
    # Is the USB-A port connected to the CM0? None: not a Cardputer Zero, or
    # it could not be read. False: the USB-SW slider is on USB, so nothing
    # plugged into USB-A can be seen. See usb_a_on().
    usb_a_on: Optional[bool] = None
    # Times the USB host controller has logged a fault since boot. More than
    # none means it may no longer notice plug changes; see kmod.host_faults().
    usb_fault: int = 0
    demo: bool = False

    # -- derived judgements ---------------------------------------------------
    @property
    def build_memory_mb(self) -> Optional[int]:
        if self.mem_total_mb is None or self.swap_total_mb is None:
            return None
        return self.mem_total_mb + self.swap_total_mb

    def build_risks(self) -> list[str]:
        """Why an out-of-tree build might fail here, in the order to fix them."""
        out = []
        if not self.headers:
            out.append(f"No kernel headers for {self.kernel or 'this kernel'}: "
                       "a driver cannot be compiled against it.")
        mem = self.build_memory_mb
        if mem is not None and mem < BUILD_MEMORY_FLOOR_MB:
            out.append(f"Only {mem} MB of memory plus swap. A Realtek build can run "
                       "out of memory here; close other apps or add swap first.")
        if self.disk_free_mb is not None and self.disk_free_mb < BUILD_DISK_FLOOR_MB:
            out.append(f"Only {self.disk_free_mb} MB free on the SD card; a build "
                       f"wants about {BUILD_DISK_FLOOR_MB} MB.")
        if self.internet is False:
            out.append("No internet: the driver source and build tools are downloaded.")
        return out

    def onboard_modules(self) -> set[str]:
        return {o.driver.replace("-", "_").lower() for o in self.onboard if o.driver}

    def to_json(self) -> dict:
        d = asdict(self)
        d["build_memory_mb"] = self.build_memory_mb
        d["build_risks"] = self.build_risks()
        return d


def _meminfo(path: str = "/proc/meminfo") -> dict[str, int]:
    out = {}
    try:
        with open(path) as fh:
            for line in fh:
                key, _, rest = line.partition(":")
                parts = rest.split()
                if parts and parts[0].isdigit():
                    out[key.strip()] = int(parts[0]) // 1024  # kB -> MB
    except OSError:
        pass
    return out


# Files only the Cardputer Zero's launcher package installs. Not the
# /usr/share/APPLaunch directory itself: this app's own package creates that
# when it installs its launcher entry, so it would prove nothing.
LAUNCHER_MARKS = ("/usr/share/APPLaunch/bin", "/usr/share/APPLaunch/preinstalled-desktop-apps.tsv")


def is_cardputer_zero(root: str = "/") -> bool:
    return any(os.path.exists(os.path.join(root, m.lstrip("/"))) for m in LAUNCHER_MARKS)


def _model() -> str:
    for p in ("/proc/device-tree/model", "/sys/firmware/devicetree/base/model"):
        try:
            return open(p, "rb").read().rstrip(b"\0").decode(errors="replace").strip()
        except OSError:
            continue
    return "unknown"


def _distro() -> str:
    try:
        for line in open("/etc/os-release"):
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return platform.system()


def _internet(timeout: float = 1.2) -> bool:
    for host in ("1.1.1.1", "9.9.9.9"):
        try:
            with socket.create_connection((host, 53), timeout=timeout):
                return True
        except OSError:
            continue
    return False


_USB_DEVICE = re.compile(r"^\d+-\d+(\.\d+)*$")     # 1-1, 1-1.3: not usb1, not 1-1:1.0


def usb_a_on(sysfs: str = "/sys/bus/usb/devices") -> Optional[bool]:
    """Whether the Cardputer Zero's USB-A port is connected to the CM0.

    The CM0 has one USB controller, and the USB-SW slider on the side sends
    it either to the USB-C port (USB: the device is a gadget to a computer)
    or to the internal hub (HUB), which carries the USB-A port and the
    Ethernet chip. On HUB the hub itself is always on the bus; on USB the bus
    holds nothing but its root hub. So "any device below a root hub" means
    HUB, and an empty bus means an adapter plugged into USB-A cannot be seen
    whatever this app does. Measured on the device, 2026-12-12, with the
    P4wnP1 gadget bound in both positions.
    """
    try:
        names = os.listdir(sysfs)
    except OSError:
        return None
    return any(_USB_DEVICE.match(n) for n in names)


def onboard_interfaces(ifaces=None) -> list[Onboard]:
    """Wireless interfaces that are not a USB or PCI adapter: the board's own.

    On the Cardputer Zero this is the BCM43xx on SDIO (brcmfmac). It carries
    the device's own network, so nothing in this app may unload its driver,
    blacklist it, or take the interface into monitor mode.
    """
    ifaces = detector.list_wireless_interfaces() if ifaces is None else ifaces
    return [Onboard(i.name, i.driver, i.bus or "unknown", i.operstate == "up")
            for i in ifaces if not i.pairable]


_SBIN = ("/usr/local/sbin", "/usr/sbin", "/sbin")


def _which(name: str) -> Optional[str]:
    """Where a tool is, for a user as well as for root. iw and the aircrack-ng
    tools live in /usr/sbin, which is on root's PATH and often not on a
    user's: a look as the user would call an installed tool missing, and the
    panel would refuse a test that root can run."""
    found = shutil.which(name)
    if found:
        return found
    return shutil.which(name, path=os.pathsep.join(_SBIN))


def gather(check_internet: bool = True) -> Device:
    d = Device()
    d.arch = platform.machine()
    d.kernel = platform.release()
    if platform.system() != "Linux":
        return d
    d.model = _model()
    # The CM0 reports a Raspberry Pi model string; the launcher's own files
    # are what make it a Cardputer Zero rather than any CM0 carrier board.
    d.is_cardputer_zero = is_cardputer_zero()
    d.distro = _distro()
    d.headers = (os.path.isdir(f"/lib/modules/{d.kernel}/build")
                 or os.path.isdir(f"/usr/src/linux-headers-{d.kernel}"))
    which = _which
    d.build_tools = bool(which("gcc") and which("make"))
    d.dkms = bool(which("dkms"))
    d.git = bool(which("git"))
    d.iw = bool(which("iw"))
    d.aircrack = bool(which("airmon-ng") and which("aireplay-ng"))
    d.nmcli = bool(which("nmcli"))
    mem = _meminfo()
    d.mem_total_mb = mem.get("MemTotal")
    d.mem_avail_mb = mem.get("MemAvailable")
    d.swap_total_mb = mem.get("SwapTotal")
    try:
        st = os.statvfs("/")
        d.disk_free_mb = st.f_bavail * st.f_frsize // (1024 * 1024)
    except OSError:
        pass
    d.onboard = onboard_interfaces()
    if d.is_cardputer_zero:
        d.usb_a_on = usb_a_on()
    if check_internet:
        d.internet = _internet()
    return d


# Simulator only: AIRDRIVER_CZ_DEMO_PORT=off shows the board with the USB-SW
# slider on USB (no adapters, port off); =empty shows the port on with
# nothing plugged in. Read only where there is no sysfs, so it cannot change
# what a real device reports.
DEMO_PORT_ENV = "AIRDRIVER_CZ_DEMO_PORT"


def demo() -> Device:
    """A stock Cardputer Zero, for the simulator. Marked demo everywhere it shows.

    The figures that can be read from the image are the image's own: kernel and
    headers from pi-gen's pinned manifest, build-essential from its package
    lists. Memory is the CM0's 512 MB less the 128 MB the image gives the GPU
    (gpu_mem=128); the real MemTotal is not measured yet. Swap and free space
    depend on the card and rpi-swap's sizing, so swap is left at zero, which
    is the cautious reading, and free space at a typical 16 GB card.
    """
    return Device(
        model="Raspberry Pi Compute Module 0 (demo)", is_cardputer_zero=True,
        arch="aarch64", kernel="6.18.39+rpt-rpi-v8",
        distro="Debian GNU/Linux 13 (trixie)", headers=True, build_tools=True,
        dkms=False, git=False, iw=False, aircrack=False, nmcli=True,
        internet=True, mem_total_mb=384, mem_avail_mb=None, swap_total_mb=0,
        disk_free_mb=9800,
        onboard=[Onboard("wlan0", "brcmfmac", "sdio", True)],
        usb_a_on=os.environ.get(DEMO_PORT_ENV) != "off", demo=True)
