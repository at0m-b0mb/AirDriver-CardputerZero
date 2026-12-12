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

import hashlib
import json
import re
import shlex
from dataclasses import dataclass, field
from typing import Optional

from airdriver.core import installer, manage
from airdriver.core.chipset_db import Chipset
from airdriver.core.installer import InstallPlan, Step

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


def guard(plan: InstallPlan, device: Device, *, build: bool = False) -> Guarded:
    spare_onboard(plan, device)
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
