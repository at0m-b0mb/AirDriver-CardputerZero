"""The verdict for one adapter on this device. Pure: no system calls.

Everything the panel says about an adapter comes from here, so it is the part
with the most tests. Two rules shape it:

* A claim is not a proof. The chipset database *claims* monitor mode and
  injection; only the radio test on this device, with the driver that is bound
  now, *proves* them. The readiness chain keeps the two visibly apart.
* The least risky working path comes first. On a 512 MB board an out-of-tree
  build is long and can fail, so when this kernel already has a driver that
  binds, installing means loading that. The build stays one key away, with
  the reason to want it stated, never chosen silently.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

from airdriver.core.chipset_db import Chipset

from .kmod import Claim, Firmware, norm
from .proofs import Proof

# States a chain stage can be in. "claimed" is drawn hollow, "proven" filled.
PROVEN, CLAIMED, PENDING, NO, UNKNOWN = "proven", "claimed", "pending", "no", "unknown"

#: Chip families AirDriver itself already warns about ("high-power cards like
#: the AWUS036ACH and AWUS1900 want USB 3.0 or a powered hub"). The Cardputer
#: Zero's USB sockets have not been measured under that load, on battery or not.
HIGH_DRAW = {"rtl8812au", "rtl8814au"}


@dataclass
class Stage:
    key: str
    label: str
    state: str
    detail: str = ""


@dataclass
class AdapterFacts:
    usb_id: str
    title: str
    transport: str = "usb"
    chipset: Optional[Chipset] = None
    contested: Optional[dict] = None
    iface_name: str = ""          # the adapter's OWN interface (never the board's)
    iface_driver: str = ""
    claims: list = field(default_factory=list)       # [Claim]
    firmware: Optional[Firmware] = None              # of the driver that would bind
    proof: Optional[Proof] = None
    kernel_source: str = "modules.alias"             # | "reference"
    kernel: str = ""
    # What the kernel has already done with this adapter, read from sysfs.
    # udev loads the matching module the moment an adapter is plugged in, so
    # "the driver is in the kernel" is rarely the whole story by the time
    # anyone looks: the module may be loaded and have failed to start it.
    module_loaded: bool = False     # the in-kernel driver's module is loaded
    driver_bound: bool = False      # ...and is bound to this device right now
    probe_error: Optional[int] = None   # the kernel's last probe error, if readable
    stalled: int = 0                # failures the bound driver logged in the last 45 s
    # A combo adapter's other half, and the board's USB host controller.
    # Measured on a Cardputer Zero with an MT7921AU: the Bluetooth half fails
    # its first commands, btusb resets the adapter in a loop, each reset
    # leaves the controller unable to stop a request, and from then on it
    # reports no plug changes and the Wi-Fi driver's requests time out. With
    # btusb kept off that half from a clean boot, the same adapter works.
    bt_ifaces: int = 0              # Bluetooth interfaces on the same USB device
    bt_off: bool = False            # AirDriver's rule keeping btusb off them exists
    bt_risk: bool = False           # this board's controller is the kind it happens on
    usb_fault: int = 0              # controller faults logged since boot


@dataclass
class Assessment:
    verdict: str          # working | starting | failing | stuck | load | firmware |
                          # build | contested | unsupported
    headline: str         # short, for the adapter list
    detail: str           # one or two sentences, for the detail view
    driver: str = ""      # the module that is bound, or would be
    driver_source: str = "none"   # bound | in-kernel | out-of-tree | none
    can_install: bool = False
    can_build: bool = False
    can_bt_off: bool = False      # turning its Bluetooth half off is offered
    stages: list = field(default_factory=list)
    cautions: list = field(default_factory=list)

    def to_json(self) -> dict:
        return asdict(self)


def _out_of_tree(chip: Optional[Chipset]) -> bool:
    return bool(chip) and any(d.method != "kernel_native" for d in chip.drivers)


def kernel_driver(f: AdapterFacts) -> str:
    """The in-kernel module that would bind, preferring the one AirDriver names."""
    wireless = [c for c in f.claims if c.wireless] or list(f.claims)
    if not wireless:
        return ""
    chip = f.chipset
    if chip and chip.kernel_native:
        want = norm(chip.kernel_native.module)
        for c in wireless:
            if norm(c.module) == want:
                return c.module
    exact = [c for c in wireless if c.exact]
    return (exact or wireless)[0].module


# Errors a USB driver's probe ends with when the device itself went quiet or
# the link dropped: nothing a different driver or a reinstall can change.
_LINK_ERRORS = {-110: "it stopped answering (timed out)",
                -71: "the USB link returned errors",
                -32: "it refused the driver's requests",
                -19: "it dropped off the bus while starting",
                -5: "the USB link returned errors"}


def probe_reason(err: Optional[int]) -> str:
    if err is None:
        return "it did not start"
    if err in _LINK_ERRORS:
        return f"{_LINK_ERRORS[err]}, error {err}"
    if err == -2:
        return "a file the driver needs is missing, error -2"
    return f"it did not start, error {err}"


def _stuck(f: AdapterFacts, kdrv: str) -> Assessment:
    """The driver is not getting through and the USB controller has logged
    the fault that explains it: nothing a driver can do until a restart."""
    times = "once" if f.usb_fault == 1 else f"{f.usb_fault} times"
    text = (f"The Cardputer's USB controller has reported a fault {times} since it "
            f"started, and {kdrv}'s requests to this adapter are no longer getting "
            "through. Nothing on this port will start until the Cardputer restarts.")
    if f.bt_ifaces and not f.bt_off:
        text += (" What sets it off is this adapter's Bluetooth half: turn that "
                 "off first, then restart.")
    elif f.bt_off:
        text += " Its Bluetooth half is already off: restart the Cardputer."
    else:
        text += " Restart it, then plug the adapter in again."
    return Assessment("stuck", "The USB port needs a restart", text, driver=kdrv,
                      driver_source="in-kernel")


def assess(f: AdapterFacts) -> Assessment:
    chip = f.chipset
    kdrv = kernel_driver(f)
    oot = _out_of_tree(chip)

    # --- verdict -------------------------------------------------------------
    if f.iface_name:
        a = Assessment("working", f"Working on {f.iface_name}",
                       f"{f.iface_driver or 'A driver'} is bound and {f.iface_name} exists.",
                       driver=f.iface_driver, driver_source="bound")
    elif f.contested:
        drivers = ", ".join(f.contested.get("drivers", ())) or "more than one driver"
        a = Assessment("contested", "Ambiguous id",
                       f"Claimed by {drivers}; the hardware revision decides. "
                       "AirDriver will not guess, because forcing the wrong driver "
                       "leaves the adapter with none. Let the kernel bind it.")
    elif kdrv:
        if f.firmware is not None and f.firmware.state == "missing":
            a = Assessment("firmware", "Firmware missing",
                           f"{kdrv} is in this kernel, but none of the firmware it asks "
                           f"for is installed ({', '.join(f.firmware.wanted[:2])}).",
                           driver=kdrv, driver_source="in-kernel", can_install=True)
        elif f.usb_fault and f.module_loaded and (
                (f.driver_bound and f.stalled >= 3)
                or (not f.driver_bound and f.probe_error in _LINK_ERRORS)):
            a = _stuck(f, kdrv)
        elif f.module_loaded and f.driver_bound and f.stalled >= 3:
            # Bound, no interface, and the driver is logging a failure every
            # few seconds: it is asking a chip that does not answer. The
            # kernel keeps at it for minutes; the answer is already known.
            a = Assessment("failing", "Not answering its driver",
                           f"{kdrv} is trying to start this adapter and the adapter "
                           f"is not answering: {probe_reason(f.probe_error)}, "
                           f"{f.stalled} times in the last 45 seconds. The kernel "
                           "keeps trying for some minutes. Installing would change nothing.",
                           driver=kdrv, driver_source="in-kernel")
        elif f.module_loaded and f.driver_bound:
            # Bound, no interface yet: the driver is still bringing the chip
            # up (firmware upload takes seconds; a failing one takes minutes).
            a = Assessment("starting", "Driver is starting it",
                           f"{kdrv} is loaded and is starting this adapter; no "
                           "interface yet. If it stays like this, the adapter is "
                           "not answering the driver.",
                           driver=kdrv, driver_source="in-kernel")
        elif f.module_loaded:
            # Loaded and not bound: the kernel already tried this driver on
            # this adapter and it did not start. Loading it again changes
            # nothing, so install is not offered.
            a = Assessment("failing", "Driver cannot start it",
                           f"{kdrv} is already loaded, and the kernel already "
                           f"tried it on this adapter: {probe_reason(f.probe_error)}. "
                           "Installing would change nothing.",
                           driver=kdrv, driver_source="in-kernel")
        else:
            a = Assessment("load", "Driver in kernel",
                           f"This kernel has {kdrv}, which binds to {f.usb_id}. "
                           "No build needed: install loads it and brings the radio up.",
                           driver=kdrv, driver_source="in-kernel", can_install=True)
    elif chip and oot:
        a = Assessment("build", "Needs a driver build",
                       f"Nothing in this kernel binds to {chip.name}. AirDriver can "
                       "build the out-of-tree driver here; on this board that is a "
                       "long compile.", driver_source="out-of-tree",
                       can_install=True)
    else:
        a = Assessment("unsupported", "No driver here",
                       f"Neither this kernel nor AirDriver's database has a driver "
                       f"for {f.usb_id}." + ("" if chip else
                       " Reporting it helps: airdriver contribute."))

    # B: build the out-of-tree driver even though something else works or loads.
    # Offered when AirDriver prefers it (the injection-grade chips), or when it
    # does not list the in-kernel driver for this chip at all.
    # A bound driver that is not the in-kernel one is already the out-of-tree
    # driver, so there is nothing better to build.
    if oot and a.verdict in ("working", "load", "firmware", "failing"):
        native_known = bool(chip.kernel_native) and norm(chip.kernel_native.module) == norm(a.driver)
        a.can_build = ((bool(chip.prefer_out_of_tree) and native_known)
                       or (not native_known and a.verdict != "working"))
    a.can_build = a.can_build or a.verdict == "build"
    # Offered wherever it can still matter: before the trouble (it works now,
    # and the next plug-in loads btusb again) and after it.
    a.can_bt_off = bool(f.bt_risk and f.bt_ifaces and not f.bt_off and f.transport == "usb"
                        and a.verdict not in ("unsupported", "contested"))

    a.stages = _stages(f, a)
    a.cautions = _cautions(f, a)
    return a


def _stages(f: AdapterFacts, a: Assessment) -> list[Stage]:
    chip = f.chipset
    st = [Stage("seen", "Seen", PROVEN, f"{f.transport.upper()} {f.usb_id}")]

    if chip:
        st.append(Stage("known", "Known", PROVEN, chip.name))
    elif a.verdict == "contested":
        st.append(Stage("known", "Known", UNKNOWN, "two drivers claim this id"))
    elif f.claims:
        st.append(Stage("known", "Known", CLAIMED, "the kernel recognises it"))
    else:
        st.append(Stage("known", "Known", NO, "not in the database"))

    drv = {"working": (PROVEN, a.driver),
           "load": (CLAIMED, f"{a.driver} in kernel"),
           "starting": (CLAIMED, f"{a.driver} starting"),
           "failing": (NO, f"{a.driver} did not start"),
           "stuck": (NO, f"{a.driver} cannot reach it"),
           "firmware": (CLAIMED, f"{a.driver}, no firmware"),
           "build": (PENDING, "needs building"),
           "contested": (UNKNOWN, "kernel's choice"),
           "unsupported": (NO, "none found")}[a.verdict]
    st.append(Stage("driver", "Driver", *drv))
    st.append(Stage("iface", "Interface", PROVEN if f.iface_name else PENDING,
                    f.iface_name or "none yet"))

    proof = f.proof if (f.proof and f.proof.valid_for(f.iface_driver)) else None
    if proof is not None:
        st.append(Stage("monitor", "Monitor", PROVEN if proof.monitor else NO,
                        f"tested {proof.at[:10]}" if proof.monitor else "failed here"))
    elif chip is not None:
        st.append(Stage("monitor", "Monitor", CLAIMED if chip.monitor_mode else NO,
                        "database claim" if chip.monitor_mode else "chip cannot"))
    else:
        st.append(Stage("monitor", "Monitor", UNKNOWN, "untested"))

    if proof is not None and proof.injection == "working":
        st.append(Stage("inject", "Injection", PROVEN, f"tested {proof.at[:10]}"))
    elif proof is not None and proof.injection == "failed":
        st.append(Stage("inject", "Injection", NO, "failed here"))
    elif chip is not None and chip.injection:
        why = "no AP in range at test" if proof is not None and proof.injection == "no_ap" \
            else f"database claim ({chip.injection_quality})"
        st.append(Stage("inject", "Injection", CLAIMED, why))
    elif chip is not None:
        st.append(Stage("inject", "Injection", NO, "chip does not inject"))
    else:
        st.append(Stage("inject", "Injection", UNKNOWN, "untested"))
    return st


def _cautions(f: AdapterFacts, a: Assessment) -> list[str]:
    chip = f.chipset
    out = []
    if a.can_bt_off and a.verdict in ("failing", "stuck"):
        out.append("On this board the usual cause is the adapter's Bluetooth half: its "
                   "driver resets the adapter over and over until the USB port gets "
                   "stuck. Turning that half off leaves the Wi-Fi alone, and Undo on "
                   "the Device page puts it back.")
    elif a.can_bt_off:
        out.append("This adapter also has a Bluetooth half. On this board its driver "
                   "can leave the USB port stuck, and then nothing on it starts. "
                   "K turns that half off; the Wi-Fi is not affected.")
    if f.bt_off and f.bt_ifaces:
        out.append("Its Bluetooth half is turned off on this board (AirDriver did that). "
                   "Undo on the Device page puts it back.")
    if a.verdict == "stuck":
        out.append("Until the restart, unplugging and plugging in is not noticed either.")
    if a.verdict == "failing" and (f.probe_error is None or f.probe_error in _LINK_ERRORS):
        out.append("An adapter that goes quiet while its driver starts it is usually "
                   "short of power. Try it through a powered USB hub; if it starts "
                   "there, the Cardputer's own sockets cannot supply what it draws.")
    if a.verdict == "failing":
        out.append("Unplug it and plug it back in to make the kernel try again. "
                   "This list updates by itself.")
    if chip and chip.id in HIGH_DRAW:
        out.append("High-draw adapter. The Cardputer Zero's USB sockets are unmeasured "
                   "under this load; if it drops out, use a powered hub.")
    if chip and chip.prefer_out_of_tree and a.driver_source in ("bound", "in-kernel") \
            and chip.kernel_native and norm(a.driver) == norm(chip.kernel_native.module):
        out.append(f"{chip.name}'s injection record is with the out-of-tree driver, "
                   f"not {a.driver}. Build it with B if you need injection.")
    if chip and a.verdict in ("load", "firmware") and not chip.kernel_native:
        out.append(f"AirDriver's database does not list {a.driver} for this chip, so "
                   "monitor mode on it is unverified. B builds the driver it recommends.")
    if a.verdict == "firmware" and f.firmware:
        out.append("Missing: " + ", ".join(f.firmware.missing[:3]))
    if f.kernel_source == "reference":
        out.append(f"Kernel facts come from the image's pinned {f.kernel} kernel, "
                   "not from this system.")
    return out
