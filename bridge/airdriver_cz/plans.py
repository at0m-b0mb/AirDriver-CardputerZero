"""Install, build, remove and tools plans for this device, and what guards them.

The plans themselves are AirDriver's: same steps, same executor, same honesty.
Three things are different on a Cardputer Zero, and they all live here.

1. **The board's own Wi-Fi is off limits.** It is the device's network and the
   launcher's Wi-Fi page depends on it. A plan that would blacklist, unload or
   remove its driver (brcmfmac on SDIO) is refused outright, not warned about.
   That matters in practice: a USB Broadcom dongle uses the same brcmfmac.
2. **Load before build.** When the running kernel already has a driver that
   binds, "install" loads it. Building is a separate, explicit choice.
3. **Builds are long here.** One A53 core compiles (morrownr's build drops to
   -j1 under 700 MB), so the per-step ceiling is raised from AirDriver's 45
   minutes, and the memory, disk and network risks are put in front of the
   person before they confirm, not discovered half way through.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
from dataclasses import dataclass, field
from typing import Optional

from airdriver.core import installer, manage
from airdriver.core.chipset_db import Chipset
from airdriver.core.installer import InstallPlan, Step

from . import ledger as L
from .assess import Assessment
from .device import Device
from .kmod import norm, valid_module

#: Per-step ceiling for a driver build on this board. AirDriver's default of 45
#: minutes is right on a laptop and would kill a healthy compile here.
BUILD_STEP_TIMEOUT = 4 * 60 * 60
STEP_TIMEOUT = installer.STEP_TIMEOUT

BUILD_METHODS = ("dkms_git", "offline", "apt")

# Firmware packages on Debian trixie, by the path prefix of the file a module asks for.
_FW_PACKAGES = (
    (("rtw88/", "rtw89/", "rtlwifi/", "rtl_nic/", "rtl"), "firmware-realtek"),
    (("mediatek/", "mt7"), "firmware-mediatek"),
    (("ath", "htc_", "ar"), "firmware-atheros"),
    (("rt2", "rt3", "rt73"), "firmware-misc-nonfree"),
    (("brcm/",), "firmware-brcm80211"),
)


def firmware_package(name: str) -> str:
    for prefixes, pkg in _FW_PACKAGES:
        if name.startswith(prefixes):
            return pkg
    return ""


@dataclass
class Guarded:
    plan: InstallPlan
    refusals: list = field(default_factory=list)   # any entry means: do not run
    risks: list = field(default_factory=list)      # shown before confirming
    step_timeout: int = STEP_TIMEOUT

    @property
    def runnable(self) -> bool:
        return not self.refusals and any(s.kind != "note" for s in self.plan.steps)

    @property
    def digest(self) -> str:
        """Sixteen hex digits that name exactly what this plan would execute.

        The panel shows a plan, the person approves it, and only then is the
        run started -- which works the plan out again, as root, from the
        system as it is by then. The digest ties the two together: the run is
        given the digest of the plan that was on screen and refuses if its own
        differs. It covers what runs (every step's command, file and content,
        in order), not the wording around it.
        """
        h = hashlib.sha256()
        h.update(self.plan.method.encode())
        for s in self.plan.steps:
            h.update(json.dumps([s.kind, s.shell or "", s.path or "", s.content or "",
                                 bool(s.privileged), bool(s.optional)]).encode())
        return h.hexdigest()[:16]

    def to_json(self) -> dict:
        p = self.plan
        steps = []
        for s in p.steps:
            if s.kind == "write":
                cmd = f"write {s.path}"
            elif s.kind == "cmd":
                cmd = (s.shell or "").strip()
            else:
                cmd = ""
            steps.append({"title": s.title, "kind": s.kind, "cmd": cmd,
                          "privileged": s.privileged, "optional": s.optional})
        return {
            "method": p.method, "summary": p.summary,
            "chipset": p.chipset.id if p.chipset else None,
            "needs_reboot": p.needs_reboot, "warnings": list(p.warnings),
            "refusals": list(self.refusals), "risks": list(self.risks),
            "runnable": self.runnable, "step_timeout_min": self.step_timeout // 60,
            "digest": self.digest, "steps": steps,
        }


# --------------------------------------------------------------------------- #
# guards                                                                      #
# --------------------------------------------------------------------------- #
_MODPROBE_R = re.compile(r"modprobe\s+(?:-[a-zA-Z]*r[a-zA-Z]*|--remove)\s+(?:'([^']+)'|(\S+))")
_RMMOD = re.compile(r"rmmod\s+(?:'([^']+)'|(\S+))")


def touched_modules(plan: InstallPlan) -> set[str]:
    """Every module the plan would blacklist, unload or remove."""
    out = set()
    if plan.chipset is not None and plan.method != "remove":
        out |= {norm(m) for m in plan.chipset.blacklist}
    for s in plan.steps:
        text = s.shell or ""
        if s.kind == "write" and s.content:
            text += "\n" + s.content
            for line in s.content.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0] in ("blacklist", "install"):
                    out.add(norm(parts[1]))
        for m in _MODPROBE_R.finditer(text):
            out.add(norm(m.group(1) or m.group(2)))
        for m in _RMMOD.finditer(text):
            out.add(norm(m.group(1) or m.group(2)))
    return out


_IFACE = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")

# The engine's three bring-up steps, by the command each runs. They were
# written for a desktop, where every radio is fair game: "rfkill unblock all",
# "ip link set <every wireless interface> up", "nmcli radio wifi on". On this
# board one of those radios is the device's own network (and its Bluetooth),
# which this app promises not to touch. So each is replaced by a version that
# does the same for every interface EXCEPT the board's own, and that prints
# no hardware address.
_SPARE = {
    "rfkill unblock all": (
        "skip=\" $(for i in {own}; do cat /sys/class/net/$i/phy80211/name 2>/dev/null; done | tr '\\n' ' ')\"; "
        "for r in /sys/class/rfkill/rfkill*; do [ -e \"$r/type\" ] || continue; "
        "[ \"$(cat \"$r/type\")\" = wlan ] || continue; n=$(cat \"$r/name\"); "
        "case \"$skip\" in *\" $n \"*) continue;; esac; "
        "echo \"[airdriver] rfkill unblock $n\"; rfkill unblock \"${{r##*rfkill}}\" 2>/dev/null || true; done"),
    "ip link set": (
        "found=0; for d in /sys/class/net/*/wireless; do [ -e \"$d\" ] || continue; "
        "i=$(basename \"$(dirname \"$d\")\"); case \" {own} \" in *\" $i \"*) continue;; esac; "
        "echo \"[airdriver] ip link set $i up\"; ip link set \"$i\" up 2>/dev/null && found=1; done; "
        "[ \"$found\" = 1 ] || echo \"[airdriver] the adapter has no interface yet\""),
    "nmcli radio wifi on": (
        "command -v nmcli >/dev/null 2>&1 || exit 0; "
        "for d in /sys/class/net/*/wireless; do [ -e \"$d\" ] || continue; "
        "i=$(basename \"$(dirname \"$d\")\"); case \" {own} \" in *\" $i \"*) continue;; esac; "
        "echo \"[airdriver] nmcli device set $i managed yes\"; "
        "nmcli device set \"$i\" managed yes 2>/dev/null || true; done"),
}


def spare_onboard(plan: InstallPlan, device: Device) -> None:
    """Rewrite the bring-up steps so they leave the board's own radio alone."""
    own = " ".join(o.name for o in device.onboard if _IFACE.match(o.name or ""))
    for s in plan.steps:
        if s.kind != "cmd" or not s.shell:
            continue
        for mark, script in _SPARE.items():
            if mark in s.shell:
                s.shell = script.format(own=own)
                break


def touches_every_radio(plan: InstallPlan) -> list:
    """Commands that act on all radios at once. None may survive spare_onboard."""
    bad = ("rfkill unblock all", "nmcli radio wifi", "nmcli radio all", "nmcli networking")
    return [s.title for s in plan.steps if s.shell and any(b in s.shell for b in bad)]


# The engine's plans are worded for a desktop terminal. On this screen a plan
# is read by the person about to approve it, so the same steps are named in
# plain words. Only the wording changes: what runs is untouched, and the
# digest does not cover titles.
_TITLES = (
    (re.compile(r"^Ensure firmware blob '([^']+)' is installed$"), r"Install the firmware it needs (\1)"),
    (re.compile(r"^Refresh package lists$"), "Refresh the package lists"),
    (re.compile(r"^Rebuild module dependency map$"), "Update the kernel's module index"),
    (re.compile(r"^Load driver module '([^']+)'$"), r"Load the driver \1"),
    (re.compile(r"^Unblock wireless radios \(rfkill\)$"), "Unblock the adapter's radio"),
    (re.compile(r"^Bring up the wireless interface\(s\)$"), "Bring the adapter's interface up"),
    (re.compile(r"^Let NetworkManager manage the adapter$"), "Hand the adapter to NetworkManager"),
    (re.compile(r"^Install '([^']+)' via apt \(auto-compiles from source if unavailable\)$"),
     r"Install \1, or build it from source if apt has none"),
    (re.compile(r"^Install apt package '([^']+)'$"), r"Install \1"),
    (re.compile(r"^Install build prerequisites \((.+)\)$"), r"Install what a build needs: \1"),
    (re.compile(r"^Build & install DKMS driver from (.+)$"), r"Build and install the driver from \1"),
    (re.compile(r"^Build & install bundled offline driver \((.+)\)$"),
     r"Build and install the bundled driver (\1)"),
    (re.compile(r"^Blacklist conflicting in-kernel modules: (.+)$"),
     r"Keep the kernel's own driver off it: \1"),
    (re.compile(r"^Unload conflicting module '([^']+)'$"), r"Unload \1"),
    (re.compile(r"^Rebuild every registered DKMS module for the running kernel$"),
     "Rebuild every built driver for this kernel"),
    (re.compile(r"^Show the resulting DKMS state$"), "Show which built drivers are ready"),
)
_METHOD_SUMMARY = {
    "apt": "Install the packaged out-of-tree driver for {chip}; if apt has none, build it from source.",
    "dkms_git": "Download the out-of-tree driver for {chip} and build it on this board.",
    "offline": "Build the bundled out-of-tree driver for {chip} on this board.",
}


def plain_words(plan: InstallPlan) -> None:
    for s in plan.steps:
        for pattern, plain in _TITLES:
            new, n = pattern.subn(plain, s.title)
            if n:
                s.title = new
                break
    chip = plan.chipset.name if plan.chipset else "this adapter"
    if plan.method == "kernel_native":
        module = next((m.group(1) for m in (re.match(r"^Load the driver (\S+)$", s.title)
                                             for s in plan.steps) if m), "")
        plan.summary = (f"Load {module}, the driver this kernel already has for {chip}. Nothing is built."
                        if module else f"Load the driver this kernel already has for {chip}. Nothing is built.")
    elif plan.method in _METHOD_SUMMARY:
        plan.summary = _METHOD_SUMMARY[plan.method].format(chip=chip)
    elif plan.method == "rebuild":
        plan.summary = "Rebuild the built drivers for the kernel this board is running."
    # bt_off and restore word their own summaries.


def guard(plan: InstallPlan, device: Device, *, build: bool = False) -> Guarded:
    spare_onboard(plan, device)
    plain_words(plan)
    g = Guarded(plan=plan)
    left = touches_every_radio(plan)
    if left:
        g.refusals.append("This plan has a step that acts on every radio at once ("
                          + "; ".join(left) + "), the board's own included. Refused.")
    onboard = device.onboard_modules()
    hit = sorted(touched_modules(plan) & onboard)
    if hit:
        names = ", ".join(o.name for o in device.onboard) or "the board's Wi-Fi"
        g.refusals.append(
            f"This plan would unload or blacklist {', '.join(hit)}, which drives "
            f"{names}: the Cardputer's own network. Refused.")
    for s in plan.steps:
        if s.shell and "check kill" in s.shell:
            g.refusals.append("This plan runs 'airmon-ng check kill', which stops "
                              "NetworkManager and with it the device's own Wi-Fi. Refused.")
            break
    is_build = build or plan.method in ("dkms_git", "offline") or (
        plan.method == "apt" and any("compiling the driver" in (s.shell or "") for s in plan.steps))
    if is_build:
        g.step_timeout = BUILD_STEP_TIMEOUT
        g.risks.extend(device.build_risks())
        g.risks.append("Expect a long compile on this board (one core). Keep it on "
                       "charge, and leave the app open until it finishes.")
    return g


# --------------------------------------------------------------------------- #
# plans                                                                       #
# --------------------------------------------------------------------------- #
def _kernel_only_plan(adapter, a: Assessment, firmware_missing: list[str],
                      has_internet: bool) -> InstallPlan:
    """Load an in-kernel driver AirDriver's database does not name for this chip."""
    module = a.driver
    if not valid_module(module):
        raise ValueError(f"refusing to load {module!r}: not a module name")
    plan = InstallPlan(adapter=adapter, chipset=adapter.chipset if adapter else None,
                       method="kernel_native",
                       summary=f"Load the in-kernel driver {module} — no build needed.",
                       needs_reboot=False)
    pkgs = sorted({p for p in (firmware_package(f) for f in firmware_missing) if p})
    if firmware_missing:
        if pkgs and has_internet:
            plan.steps.append(Step(
                title=f"Install firmware ({', '.join(pkgs)})",
                shell="sudo apt-get install -y " + " ".join(shlex.quote(p) for p in pkgs),
                privileged=True, optional=True))
        else:
            plan.warnings.append(
                f"{module} needs firmware that is not installed ({', '.join(firmware_missing[:2])})"
                + (f"; it is in {', '.join(pkgs)}." if pkgs else "."))
    plan.steps.append(Step(title="Rebuild module dependency map",
                           shell="sudo depmod -a", privileged=True, optional=True))
    plan.steps.append(Step(
        title=f"Load driver module '{module}'",
        shell=f"sudo modprobe {shlex.quote(module)} || echo \"[airdriver] modprobe {module} "
              "failed — the verification below says why\"",
        privileged=True, optional=True))
    installer._append_bringup(plan)
    return plan


def install_plan(adapter, a: Assessment, sysinfo, device: Device, *,
                 build: bool = False, firmware_missing: Optional[list] = None) -> Guarded:
    chip: Optional[Chipset] = adapter.chipset if adapter else None
    if build:
        if chip is None:
            raise ValueError("Nothing to build: AirDriver does not know this chip.")
        plan = installer.build_plan(adapter, sysinfo, force_dkms=True)
        return guard(plan, device, build=True)
    if a.verdict in ("load", "firmware"):
        if chip is not None and chip.kernel_native and norm(chip.kernel_native.module) == norm(a.driver):
            plan = installer.build_plan(adapter, sysinfo, prefer_kernel=True)
            if plan.method == "kernel_native":
                return guard(plan, device)
        plan = _kernel_only_plan(adapter, a, firmware_missing or [], bool(device.internet))
        return guard(plan, device)
    if a.verdict == "build" and chip is not None:
        plan = installer.build_plan(adapter, sysinfo, force_dkms=True)
        return guard(plan, device, build=True)
    plan = InstallPlan(adapter=adapter, chipset=chip, method="none",
                       summary=a.detail, needs_reboot=False)
    plan.steps.append(Step(title="Nothing to install", kind="note"))
    return guard(plan, device)


def remove_plan(chip: Chipset, sysinfo, device: Device) -> Guarded:
    plan = installer.build_remove_plan(chip, sysinfo)
    g = guard(plan, device)
    # A remove plan unloads the chip's own modules; if one of them is the
    # board's driver (a USB Broadcom dongle shares brcmfmac), refuse.
    from airdriver.core.verify import expected_modules
    shared = sorted({norm(m) for m in expected_modules(chip)} & device.onboard_modules())
    if shared and not any("own network" in r for r in g.refusals):
        g.refusals.append(f"Removing {chip.name} would unload {', '.join(shared)}, "
                          "which also drives the Cardputer's own Wi-Fi. Refused.")
    return g


def rebuild_plan(sysinfo, device: Device) -> Guarded:
    return guard(manage.build_rebuild_plan(sysinfo), device, build=True)


# --------------------------------------------------------------------------- #
# undo: take away everything the ledger says AirDriver added                   #
# --------------------------------------------------------------------------- #
def protected_modules(device: Device, sysfs: str = "/sys/module") -> set:
    """The board's own driver and every module it stands on. Undo never tries
    to unload these, even if a run happened to be the one that loaded them."""
    keep = set(device.onboard_modules())
    grew = True
    while grew:
        grew = False
        try:
            names = os.listdir(sysfs)
        except OSError:
            break
        for name in names:
            if name in keep:
                continue
            try:
                holders = set(os.listdir(os.path.join(sysfs, name, "holders")))
            except OSError:
                continue
            if holders & keep:
                keep.add(name)
                grew = True
    return keep


_PURGE = r"""set -e
export DEBIAN_FRONTEND=noninteractive LC_ALL=C
# What else apt would take with them. Anything not in this list was not
# installed by AirDriver, so a removal that needs it is not done.
others() {
  apt-get -s purge "$@" 2>/dev/null | awk '$1=="Remv"||$1=="Purg"{print $2}' \
    | sed 's/:.*//' | sort -u | grep -vxF __EACH__ || true
}
EXTRA="$(others __ALL__)"
if [ -z "$EXTRA" ]; then
  apt-get purge -y __ALL__
else
  echo "[airdriver] other software now uses some of these; removing them one at a time"
  for p in __ALL__; do
    E="$(others "$p")"
    if [ -z "$E" ]; then
      apt-get purge -y "$p" || echo "[airdriver] could not remove $p"
    else
      echo "[airdriver] kept $p: removing it would also remove $(echo $E)"
    fi
  done
fi
echo "[airdriver] package removal finished"
"""


def _counted(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# udev re-reads its rules by itself when a file changes; this only makes it
# prompt. Where there is no udev (a container) there is nothing to tell.
_UDEV_RELOAD = "if command -v udevadm >/dev/null 2>&1; then udevadm control --reload; fi"


def restore_plan(led: "L.Ledger", device: Device) -> Guarded:
    """Remove what the ledger holds: exactly that, in the order that leaves
    nothing half removed. `led` is what is still on the system."""
    q = shlex.quote
    plan = InstallPlan(adapter=None, chipset=None, method="restore",
                       summary="Remove everything AirDriver added to this system.",
                       needs_reboot=False)
    keep = protected_modules(device)
    modules = [m for m in led.modules if valid_module(m) and norm(m) not in keep]
    if not (led.lasting() or modules):
        plan.summary = "AirDriver has added nothing to this system."
        plan.steps.append(Step(title="Nothing to remove", kind="note"))
        return guard(plan, device)

    parts = []
    if led.packages:
        parts.append(_counted(len(led.packages), "package", "packages"))
    if led.dkms:
        parts.append(_counted(len(led.dkms), "built driver", "built drivers"))
    n_files = len(led.files) + len(led.dirs)
    if n_files:
        parts.append(_counted(n_files, "file", "files"))
    if led.config:
        parts.append(_counted(len(led.config), "changed setting", "changed settings"))
    if modules:
        parts.append(_counted(len(modules), "loaded module", "loaded modules"))
    plan.summary = "Remove what AirDriver added: " + ", ".join(parts) + "."

    if modules:
        lines = [f"modprobe -r {q(m)} 2>/dev/null || true" for m in modules]
        lines += lines      # a second pass catches a module freed by the first
        lines.append("for m in " + " ".join(q(m) for m in modules) + "; do")
        lines.append('  if [ -d "/sys/module/$m" ]; then echo "[airdriver] $m is in use: it stays '
                     'loaded until the adapter is unplugged or the board restarts"; fi')
        lines.append("done")
        shown = ", ".join(modules[:4]) + (f" and {len(modules) - 4} more" if len(modules) > 4 else "")
        plan.steps.append(Step(title=f"Unload the modules it loaded: {shown}",
                               shell="\n".join(lines), privileged=True, optional=True))
    for d in led.dkms:
        plan.steps.append(Step(
            title=f"Remove the built driver {d}", privileged=True, optional=True,
            shell=f"dkms remove {q(d)} --all || echo \"[airdriver] dkms could not remove {d}; "
                  "its files are deleted below\""))
    if led.packages:
        every = " ".join(q(p) for p in led.packages)
        each = " ".join("-e " + q(p) for p in led.packages)
        shown = ", ".join(led.packages[:5]) + (f" and {len(led.packages) - 5} more"
                                               if len(led.packages) > 5 else "")
        plan.steps.append(Step(
            title=f"Remove {_counted(len(led.packages), 'package', 'packages')} it installed: {shown}",
            shell=_PURGE.replace("__ALL__", every).replace("__EACH__", each), privileged=True))
    for path, b64 in sorted(led.config.items()):
        raw = base64.b64decode(b64)
        try:
            text = raw.decode("utf-8")
            plan.steps.append(Step(title=f"Put {path} back as it was", kind="write", path=path,
                                   content=text, privileged=True))
        except UnicodeDecodeError:
            plan.steps.append(Step(title=f"Put {path} back as it was", privileged=True,
                                   shell=f"printf %s {q(b64)} | base64 -d > {q(path)}"))
    # Files one by one while they are few, so each is named on the review;
    # beyond that, one step per directory.
    if len(led.files) <= 6:
        for f in led.files:
            plan.steps.append(Step(title=f"Delete {f}", shell=f"rm -f -- {q(f)}",
                                   privileged=True, optional=True))
    else:
        by_dir: dict = {}
        for f in led.files:
            by_dir.setdefault(os.path.dirname(f), []).append(f)
        for d, files in sorted(by_dir.items()):
            plan.steps.append(Step(
                title=f"Delete {_counted(len(files), 'file', 'files')} it created in {d}",
                shell="\n".join(f"rm -f -- {q(f)}" for f in files),
                privileged=True, optional=True))
    for d in led.dirs:
        plan.steps.append(Step(title=f"Delete {d}", shell=f"rm -rf -- {q(d)}",
                               privileged=True, optional=True))
    if any(p.startswith(BT_RULES_DIR + "/") for p in list(led.files) + list(led.config)):
        plan.steps.append(Step(title="Tell the system its rules changed", shell=_UDEV_RELOAD,
                               privileged=True, optional=True))
    if led.dkms or led.files or led.dirs or led.packages:
        plan.steps.append(Step(title="Rebuild module dependency map",
                               shell="if command -v depmod >/dev/null 2>&1; then depmod -a; fi",
                               privileged=True, optional=True))
    plan.steps.append(Step(title="Forget AirDriver's own records and radio-test results", kind="note"))

    if led.upgraded:
        names = ", ".join(u[0] for u in led.upgraded[:4])
        plan.warnings.append(f"{_counted(len(led.upgraded), 'package was', 'packages were')} updated "
                             f"along the way ({names}) and stay updated.")
    if led.interrupted:
        plan.warnings.append("One run was cut off before it could write down what it did. "
                             "Everything that changed until the next run is counted as its own: "
                             "read the list before you confirm.")
    if modules:
        plan.warnings.append("A driver this kernel ships loads again by itself the next time "
                             "its adapter is plugged in. That is how the board was before.")
    return guard(plan, device)


# --------------------------------------------------------------------------- #
# a combo adapter's Bluetooth half                                            #
# --------------------------------------------------------------------------- #
BT_RULES_DIR = "/etc/udev/rules.d"
_USB_ID = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{4}$")
_PLAIN = re.compile(r"[^A-Za-z0-9 ._+/()-]")


def bt_rule_path(usb_id: str, rules_dir: str = BT_RULES_DIR) -> str:
    """Where the rule for one adapter lives. Before 80-drivers.rules, so it is
    applied before udev would load btusb for the interface."""
    vid, pid = usb_id.lower().split(":")
    return os.path.join(rules_dir, f"60-airdriver-cz-bluetooth-off-{vid}-{pid}.rules")


def bt_rule(usb_id: str, title: str = "") -> str:
    """A udev rule that leaves the Bluetooth interfaces of one adapter model
    unused: no driver may bind to them, and btusb is not loaded for them.
    Only interfaces of that vendor:product with the Bluetooth class match;
    the adapter's Wi-Fi interface and every other Bluetooth device are not
    touched."""
    if not _USB_ID.match(usb_id.lower()):
        raise ValueError(f"{usb_id!r} is not a vid:pid")
    vid, pid = usb_id.lower().split(":")
    name = _PLAIN.sub("", title or "")[:60].strip() or "this adapter"
    return (
        f"# Written by AirDriver. Keeps the Bluetooth half of {name} ({vid}:{pid}) unused.\n"
        "# On this board that half's driver (btusb) resets the adapter in a loop, which\n"
        "# leaves the USB controller stuck and the adapter's Wi-Fi unable to start.\n"
        "# Delete this file, or use Undo in AirDriver, to give the Bluetooth half back.\n"
        'ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_interface", '
        f'ATTRS{{idVendor}}=="{vid}", ATTRS{{idProduct}}=="{pid}", '
        'ATTR{bInterfaceClass}=="e0", ATTR{bInterfaceSubClass}=="01", '
        'ATTR{bInterfaceProtocol}=="01", ENV{MODALIAS}="", ATTR{authorized}="0"\n')


def bt_off_plan(adapter, usb_id: str, title: str, device: Device, *, bt_ifaces: int,
                already: bool, stuck: bool, driver_loaded: bool = False) -> Guarded:
    """Turn off the Bluetooth half of a Wi-Fi + Bluetooth adapter on this board.

    The rule acts when the adapter is next plugged in. Two cases need a
    restart instead: the USB port is stuck (a plug-in would not be noticed),
    or btusb is already loaded (the kernel hands it the adapter before the
    rule is read, and taking it away again is the very thing that sticks the
    port)."""
    plan = InstallPlan(adapter=adapter, chipset=adapter.chipset if adapter else None,
                       method="bt_off",
                       summary=f"Turn off the Bluetooth half of {title}, so that its Wi-Fi can start.",
                       needs_reboot=bool(stuck or driver_loaded))
    if not bt_ifaces:
        plan.summary = f"{title} has no Bluetooth half."
        plan.steps.append(Step(title="Nothing to turn off", kind="note"))
        return guard(plan, device)
    if already:
        plan.summary = f"The Bluetooth half of {title} is already turned off."
        plan.steps.append(Step(title="Nothing to change", kind="note"))
        return guard(plan, device)
    path = bt_rule_path(usb_id)
    plan.steps.append(Step(title="Write a rule that keeps its Bluetooth half unused",
                           kind="write", path=path, content=bt_rule(usb_id, title),
                           privileged=True))
    plan.steps.append(Step(title="Tell the system to read the new rule", shell=_UDEV_RELOAD,
                           privileged=True, optional=True))
    plan.steps.append(Step(title="The Wi-Fi half and other Bluetooth devices are not touched",
                           kind="note"))
    if stuck:
        plan.warnings.append("The USB port is stuck now. The adapter can start once the "
                             "Cardputer has restarted; leave it plugged in.")
    elif driver_loaded:
        plan.warnings.append("The Bluetooth driver is already loaded, so this takes effect "
                             "when the Cardputer restarts.")
    else:
        plan.warnings.append("It takes effect the next time the adapter is plugged in: "
                             "unplug it and plug it back in afterwards.")
    plan.warnings.append("Undo on the Device page removes the rule again.")
    return guard(plan, device)


def restart_plan(device: Device) -> Guarded:
    """Restart the board. Asked for by the owner, reviewed like any plan: the
    panel never restarts anything by itself."""
    plan = InstallPlan(adapter=None, chipset=None, method="restart",
                       summary="Restart the Cardputer now. Everything running on it stops, "
                               "and it comes back by itself in about half a minute.",
                       needs_reboot=False)
    plan.steps.append(Step(title="Restart the Cardputer", shell="systemctl reboot",
                           privileged=True))
    plan.warnings.append("Leave the adapters plugged in.")
    return guard(plan, device)


def tools_plan(device: Device) -> Guarded:
    want = []
    if not device.iw:
        want.append("iw")
    if not device.aircrack:
        want.append("aircrack-ng")
    plan = InstallPlan(adapter=None, chipset=None, method="tools",
                       summary="Install the radio test tools: " + (", ".join(want) or "nothing missing"),
                       needs_reboot=False)
    if want:
        plan.steps.append(Step(title="Refresh package lists", shell="sudo apt-get update",
                               privileged=True, optional=True))
        plan.steps.append(Step(title=f"Install {' and '.join(want)}",
                               shell="sudo apt-get install -y " + " ".join(want),
                               privileged=True))
    else:
        plan.steps.append(Step(title="Nothing to install", kind="note"))
    g = guard(plan, device)
    if want and device.internet is False:
        g.refusals.append("No internet connection: apt cannot download the tools.")
    return g
