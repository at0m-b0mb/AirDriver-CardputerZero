"""The bridge between the on-device panel and the AirDriver engine.

The panel never parses human text. Every command prints JSON: one document for
questions (snapshot, lookup, plan, drivers), one JSON object per line for
anything that runs (run, radio), ending in an ``end`` event that carries the
verdict. Read-only commands run as the user; anything that changes the system
refuses unless it is root, which the panel arranges through sudo only after
the person has seen the plan and confirmed it.

    bridge snapshot                     adapters, device health, kernel table
    bridge lookup <vid:pid | text>      what AirDriver and this kernel know
    bridge plan install <vid:pid> [--build]
    bridge plan tools | rebuild | remove <chipset>
    bridge plan btoff <vid:pid>         turn off a combo adapter's Bluetooth half
    bridge plan restore                 take away everything AirDriver added
    bridge plan restart                 restart the board
    bridge run  <same as plan> [--expect <digest>]
                                        (root) executes, streaming events; with
                                        --expect, only the plan that was reviewed
    bridge radio <vid:pid>              (root) prove monitor + injection
    bridge drivers                      DKMS drivers and their kernels
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import time
from typing import Optional

from airdriver import __version__ as ENGINE_VERSION
from airdriver.core import detector, manage, system, verify
from airdriver.core.chipset_db import ChipsetDB
from airdriver.core.installer import Executor
from airdriver.core.system import SystemInfo

from . import __version__, assess as A, device as D, kmod, ledger, plans, proofs, radio

USB_ID = re.compile(r"^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$")
CHIPSET_ID = re.compile(r"^[a-z0-9_.-]{2,40}$")
STEP_HEADER = re.compile(r"^\[(\d+)/(\d+)\]\s+(.*)$")


class Stopped(BaseException):
    """The panel asked the run to stop (SIGTERM, relayed by sudo).

    A BaseException on purpose, like KeyboardInterrupt. The engine's executor
    wraps every step in ``except Exception`` so that a failing optional step
    does not end a run; as an Exception, a stop that landed in an optional
    step was logged as that step's failure and the run carried on, with
    SIGTERM by then ignored, so it could not be stopped a second time either.
    """


def _on_term(signum, frame):  # noqa: ARG001 - signal handler signature
    # Once is enough: ignore any repeat, then stop everything this run started.
    # A step's shell and its children (apt, make, gcc) share our process group;
    # we ignore the signal ourselves so we live to restore the radio and to
    # report what happened.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        os.killpg(os.getpgrp(), signal.SIGTERM)
    except OSError:
        pass
    raise Stopped()


def _stoppable() -> None:
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _on_term)


STOPPED_NOTE = ("Stopped. If it was in the middle of installing a package, run "
                "'sudo dpkg --configure -a' before the next install.")


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


_MAC = re.compile(r"(?i)\b[0-9a-f]{2}(?::[0-9a-f]{2}){5}\b")


def mask_addresses(text: str) -> str:
    """Hardware addresses out of anything shown or logged: a screen can be
    photographed and a log pasted, and neither needs to identify the radio."""
    return _MAC.sub("xx:xx:xx:xx:xx:xx", text)


_CLI_HINT = re.compile(r",?\s*(?:and|then)?\s*run:?\s+airdriver\s+[\w-]+\.?", re.I)


def device_words(messages, device) -> list:
    """The engine's health notes, as they should read on this device.

    They were written for the desktop tool: they send people to an
    `airdriver` command this device does not have, and to "a different USB
    port" on a board that has one. Same facts, this device's words.
    """
    out = []
    for m in messages:
        if not m.strip():
            continue
        m = mask_addresses(m)
        if "airdriver " in m:
            m = _CLI_HINT.sub("", m).rstrip(" ,;:")
            m = (m + ". The list updates by itself.") if m else ""
        if device.is_cardputer_zero and "different USB port" in m:
            m = ("If it still doesn't show, try it through a powered USB hub: "
                 "the board's sockets may not supply what the adapter draws.")
        if m and m not in out:
            out.append(m)
    return out


# Runs that add nothing to the system, so no picture is taken round them: the
# undo, and a restart (whose "after" picture would be taken as it goes down).
UNLEDGERED = ("restore", "restart")
DEMO_STUCK_ENV = "AIRDRIVER_CZ_DEMO_STUCK"
DEMO_WORKING_ENV = "AIRDRIVER_CZ_DEMO_WORKING"


def _demo() -> bool:
    # The same boundary AirDriver uses: demo data only where there is no sysfs.
    return not detector.have_sysfs()


# --------------------------------------------------------------------------- #
# gathering                                                                   #
# --------------------------------------------------------------------------- #
class World:
    """One consistent reading of the system, shared by every command."""

    def __init__(self, check_internet: bool = True):
        self.demo = _demo()
        self.db = ChipsetDB.load()
        self.device = D.demo() if self.demo else D.gather(check_internet=check_internet)
        self.table = kmod.load_reference() if self.demo else kmod.load(self.device.kernel)
        self.adapters = detector.detect(self.db)
        # One read of the kernel log for everything a snapshot asks of it.
        self.klog = None if self.demo else kmod.kernel_log()
        self.device.usb_fault = kmod.host_faults(self.klog)
        if self.demo and os.environ.get(DEMO_STUCK_ENV):
            # Simulator: the stuck USB port, with the adapter it was measured
            # with (a Wi-Fi + Bluetooth combo) as the only one plugged in.
            self.device.usb_fault = 6
            combo = detector.Adapter(
                bus="001", device="004", vid="0e8d", pid="7961",
                description="MediaTek MT7921AU 802.11ax and Bluetooth",
                chipset=self.db.match_usb("0e8d:7961"), is_demo=True)
            # =pair: beside an adapter that is up, as on the bench.
            keep = [a for a in self.adapters if a.usb_id == "0cf3:9271"] \
                if os.environ.get(DEMO_STUCK_ENV) == "pair" else []
            self.adapters = keep + [combo]
        if self.demo and os.environ.get(D.DEMO_PORT_ENV) in ("off", "empty"):
            self.adapters = []       # simulator: the empty Adapters page
        self.proofs = proofs.load()
        if self.demo:
            self.sysinfo = SystemInfo(os="Linux (demo)", is_linux=False, distro_id="debian",
                                      distro_name=self.device.distro, is_debian_based=True,
                                      arch="aarch64", kernel_release=self.device.kernel,
                                      headers_installed=True, build_tools=True,
                                      secure_boot="off", has_internet=True)
        else:
            self.sysinfo = system.gather(check_internet=False)
            self.sysinfo.has_internet = bool(self.device.internet)

    def facts(self, a) -> A.AdapterFacts:
        iface = a.bound_interface
        if iface is not None and not iface.pairable:
            iface = None   # never the board's own interface
        claims = []
        if self.table.source == "modules.alias":
            claims = self.table.claims_for_modalias(kmod.device_modaliases(a.sysfs_path))
        if not claims:
            claims = self.table.claims_for_id(a.usb_id)
        f = A.AdapterFacts(
            usb_id=a.usb_id, title=a.title, transport=a.transport, chipset=a.chipset,
            contested=self.db.contested(a.usb_id) if a.chipset is None else None,
            iface_name=iface.name if iface else "", iface_driver=iface.driver if iface else "",
            claims=claims, proof=self.proofs.get(a.usb_id),
            kernel_source=self.table.source, kernel=self.table.kernel)
        if self.demo and a.usb_id == "0cf3:9271" and (
                os.environ.get(DEMO_WORKING_ENV) or os.environ.get(DEMO_STUCK_ENV) == "pair"):
            # Simulator only: an adapter that is up, so the radio test's
            # screens can be reached.
            f.iface_name, f.iface_driver = "wlan1", A.kernel_driver(f)
        if not self.demo and not f.iface_name:
            kdrv = A.kernel_driver(f)
            if kdrv:
                f.firmware = kmod.firmware_for(kdrv)
                # What the kernel has already done with it: udev loads the
                # module at plug-in, so "in the kernel" is not the whole story.
                f.module_loaded = kmod.module_loaded(kdrv)
                f.driver_bound = kmod.norm(kdrv) in kmod.bound_drivers(a.sysfs_path)
                if f.module_loaded and not f.driver_bound:
                    f.probe_error = kmod.probe_error(a.sysfs_path, kdrv, log=self.klog)
                elif f.module_loaded:
                    f.stalled, f.probe_error = kmod.probe_trouble(a.sysfs_path, kdrv, log=self.klog)
        elif self.demo and os.environ.get(DEMO_STUCK_ENV) and a.usb_id == "0e8d:7961":
            # Simulator only: a combo adapter on a stuck USB port.
            f.module_loaded, f.driver_bound, f.stalled, f.probe_error = True, True, 14, -110
            f.bt_ifaces = 3
            # =btoff: the same, after its Bluetooth half was turned off.
            f.bt_off = os.environ.get(DEMO_STUCK_ENV) == "btoff"
        elif self.demo and os.environ.get("AIRDRIVER_CZ_DEMO_FAILING") and A.kernel_driver(f):
            # Simulator only: show an adapter whose driver loaded and gave up.
            f.module_loaded, f.driver_bound, f.probe_error = True, False, -110
        if not self.demo and a.transport == "usb":
            f.bt_ifaces = kmod.bluetooth_interfaces(a.sysfs_path)
            f.bt_off = os.path.exists(plans.bt_rule_path(a.usb_id))
        # Seen on this board's controller; not claimed for any other.
        f.bt_risk = bool(self.device.is_cardputer_zero)
        f.usb_fault = self.device.usb_fault
        return f

    def find(self, usb_id: str):
        uid = usb_id.lower()
        for a in self.adapters:
            if a.usb_id == uid:
                return a
        return None


def _chip_json(c) -> Optional[dict]:
    if c is None:
        return None
    return {"id": c.id, "name": c.name, "vendor": c.vendor, "wifi": c.wifi, "band": c.band,
            "monitor_mode": c.monitor_mode, "injection": c.injection,
            "injection_quality": c.injection_quality,
            "prefer_out_of_tree": c.prefer_out_of_tree,
            "examples": list(c.adapters[:4]),
            "kernel_native": c.kernel_native.module if c.kernel_native else None,
            "drivers": [d.method for d in c.best_drivers()]}


def _adapter_json(w: World, a) -> dict:
    f = w.facts(a)
    verdict = A.assess(f)
    return {
        "usb_id": a.usb_id, "title": a.title, "description": a.description,
        "transport": a.transport, "demo": a.is_demo,
        "chipset": _chip_json(a.chipset), "contested": f.contested,
        "iface": {"name": f.iface_name, "driver": f.iface_driver,
                  "mode": a.bound_interface.mode if a.bound_interface else ""} if f.iface_name else None,
        "kernel_claims": [{"module": c.module, "exact": c.exact, "wireless": c.wireless}
                          for c in f.claims[:6]],
        "firmware": ({"state": f.firmware.state, "wanted": f.firmware.wanted[:6],
                      "missing": f.firmware.missing[:6]} if f.firmware else None),
        "assessment": verdict.to_json(),
    }


def _rank(a_json: dict) -> tuple:
    order = {"working": 0, "starting": 1, "load": 2, "firmware": 3, "build": 4,
             "contested": 5, "stuck": 6, "failing": 6, "unsupported": 7}
    chip = a_json["chipset"] or {}
    q = {"excellent": 0, "good": 1, "fair": 2, "poor": 3}.get(chip.get("injection_quality") or "", 4)
    return (order.get(a_json["assessment"]["verdict"], 9), q, a_json["usb_id"])


# --------------------------------------------------------------------------- #
# commands                                                                    #
# --------------------------------------------------------------------------- #
def cmd_snapshot(args) -> int:
    w = World(check_internet=not args.no_internet)
    adapters = sorted((_adapter_json(w, a) for a in w.adapters), key=_rank)
    _emit({"t": "snapshot", "bridge": __version__, "engine": ENGINE_VERSION,
           "demo": w.demo, "at": int(time.time()),
           "kernel_table": {"kernel": w.table.kernel, "source": w.table.source},
           "db": {"families": len(w.db), "ids": w.db.usb_id_count()},
           "device": w.device.to_json(), "adapters": adapters,
           "added": ledger.summary(added(w))})
    return 0


def cmd_lookup(args) -> int:
    q = args.query.strip().lower()
    db = ChipsetDB.load()
    table = kmod.load_reference() if _demo() else kmod.load()
    out = {"t": "lookup", "query": q, "kernel_table": {"kernel": table.kernel, "source": table.source},
           "matches": [], "kernel_claims": [], "contested": None}
    out["by_id"] = bool(USB_ID.match(q))
    if USB_ID.match(q):
        chip = db.match_usb(q)
        if chip:
            out["matches"].append(_chip_json(chip))
        out["contested"] = db.contested(q)
        out["kernel_claims"] = [{"module": c.module, "exact": c.exact, "wireless": c.wireless}
                                for c in table.claims_for_id(q)[:6]]
    elif 2 <= len(q) <= 40:
        for c in db.all():
            hay = " ".join([c.id, c.name, c.vendor] + list(c.adapters)).lower()
            if q in hay:
                out["matches"].append(_chip_json(c))
        out["matches"] = out["matches"][:12]
    # What this kernel would bind for each family: the first of its ids (up to
    # eight checked, to keep a broad search quick) that an in-kernel wireless
    # module claims exactly. Empty means none of those ids is claimed here.
    for m in out["matches"]:
        chip = db.get(m["id"])
        m["kernel_here"] = ""
        for uid in (chip.usb_ids[:8] if chip else ()):
            hit = next((c for c in table.claims_for_id(uid) if c.exact and c.wireless), None)
            if hit:
                m["kernel_here"] = hit.module
                break
    _emit(out)
    return 0


DEMO_ADDED_ENV = "AIRDRIVER_CZ_DEMO_ADDED"


def _demo_ledger() -> "ledger.Ledger":
    """The simulator's ledger: what a driver build would have left behind."""
    if os.environ.get(DEMO_ADDED_ENV) == "none":
        return ledger.Ledger()
    return ledger.Ledger(
        packages=["bc", "build-essential", "dkms", "git", "libelf-dev"],
        dkms=["rtl88x2bu/5.13.1"],
        modules=["88x2bu"],
        files=["/etc/modprobe.d/airdriver-blacklist.conf"],
        dirs=["/usr/src/rtl88x2bu-5.13.1"],
        runs=[{"at": "2026-12-12T20:05:53", "kind": "install", "target": "0bda:b812"}])


def added(w: World) -> "ledger.Ledger":
    """What AirDriver has added and is still there."""
    if w.demo:
        return _demo_ledger()
    led = ledger.effective()
    if led.empty():
        return led
    return ledger.still_there(led)


def _build_guarded(w: World, args) -> plans.Guarded:
    if args.kind == "restore":
        return plans.restore_plan(added(w), w.device)
    if args.kind == "install":
        a = w.find(args.target or "")
        if a is None:
            raise LookupError(f"{args.target} is not plugged in.")
        f = w.facts(a)
        verdict = A.assess(f)
        return plans.install_plan(a, verdict, w.sysinfo, w.device, build=args.build,
                                  firmware_missing=f.firmware.missing if f.firmware else [])
    if args.kind == "btoff":
        a = w.find(args.target or "")
        if a is None:
            raise LookupError(f"{args.target} is not plugged in.")
        f = w.facts(a)
        verdict = A.assess(f)
        return plans.bt_off_plan(a, a.usb_id, a.title, w.device, bt_ifaces=f.bt_ifaces,
                                 already=f.bt_off, stuck=verdict.verdict == "stuck",
                                 driver_loaded=not w.demo and kmod.module_loaded("btusb"))
    if args.kind == "tools":
        return plans.tools_plan(w.device)
    if args.kind == "restart":
        return plans.restart_plan(w.device)
    if args.kind == "rebuild":
        return plans.rebuild_plan(w.sysinfo, w.device)
    if args.kind == "remove":
        chip = w.db.get(args.target or "")
        if chip is None:
            raise LookupError(f"{args.target} is not a chipset in the database.")
        return plans.remove_plan(chip, w.sysinfo, w.device)
    raise LookupError(f"unknown plan kind {args.kind!r}")


def _check_target(args) -> Optional[str]:
    if args.kind in ("install", "btoff") and not USB_ID.match(args.target or ""):
        return f"{args.kind} needs a vid:pid, such as 0bda:8812"
    if args.kind == "remove" and not CHIPSET_ID.match(args.target or ""):
        return "remove needs a chipset id, such as rtl8812au"
    return None


def cmd_plan(args) -> int:
    bad = _check_target(args)
    if bad:
        _emit({"t": "error", "message": bad})
        return 2
    w = World()
    try:
        g = _build_guarded(w, args)
    except (LookupError, ValueError) as exc:
        _emit({"t": "error", "message": str(exc)})
        return 2
    _emit({"t": "plan", "kind": args.kind, "target": args.target, "build": args.build,
           "demo": w.demo, **g.to_json()})
    return 0


def _needs_root(demo: bool) -> bool:
    return not demo and not (hasattr(os, "geteuid") and os.geteuid() == 0)


def cmd_run(args) -> int:
    bad = _check_target(args)
    if bad:
        _emit({"t": "end", "ok": False, "message": bad})
        return 2
    w = World()
    if _needs_root(w.demo):
        _emit({"t": "end", "ok": False, "code": "needs_root",
               "message": "Changing drivers needs root; the panel runs this through sudo."})
        return 3
    if not w.demo:
        # A run that was killed left its "before" picture behind. Write down
        # what it added now, as root, before anything else changes.
        ledger.settle(interrupted=True)
    try:
        g = _build_guarded(w, args)
    except (LookupError, ValueError) as exc:
        _emit({"t": "end", "ok": False, "message": str(exc)})
        return 2
    plan = g.plan
    n = len(plan.steps)
    expect = getattr(args, "expect", None)
    if expect and expect != g.digest:
        # The system changed between the review and the run (firmware arrived,
        # a driver bound, the adapter was swapped): what would run now is not
        # what was approved. Nothing has been executed yet, and nothing is.
        _emit({"t": "end", "ok": False, "refused": True, "code": "plan_changed",
               "message": "The plan changed after you reviewed it, so nothing was run. "
                          "Open the adapter again and review the new plan."})
        return 4
    _emit({"t": "begin", "kind": args.kind, "summary": plan.summary, "steps": n,
           "demo": w.demo, "warnings": plan.warnings, "risks": g.risks})
    if not g.runnable:
        _emit({"t": "end", "ok": False, "message": (g.refusals or ["Nothing to run."])[0],
               "refused": bool(g.refusals)})
        return 4

    _stoppable()
    if w.demo:
        ok = _demo_run(plan)
    else:
        def log(text: str) -> None:
            for line in str(text).splitlines():
                m = STEP_HEADER.match(line.strip())
                if m:
                    _emit({"t": "step", "i": int(m.group(1)), "n": int(m.group(2)),
                           "title": m.group(3)})
                elif line.strip():
                    _emit({"t": "log", "s": mask_addresses(line.rstrip())[:240]})
        if args.kind not in UNLEDGERED:
            # Picture the system before this run, so that whatever it adds can
            # be taken away again. Settled in `finally`: a run that fails or is
            # stopped half way has still added things.
            ledger.begin(args.kind, args.target)
        try:
            ok = Executor(w.sysinfo, dry_run=False, step_timeout=g.step_timeout).run(plan, log=log)
        finally:
            if args.kind not in UNLEDGERED:
                ledger.settle()

    end = {"t": "end", "ok": ok, "kind": args.kind, "needs_reboot": plan.needs_reboot}
    if args.kind == "restore":
        left = _after_restore(w, ok)
        end["left"] = ledger.summary(left)
        # What is left is the authority on an undo, not the steps' exit codes:
        # a step that had nothing to do is not a failure, and steps that all
        # "succeeded" while something stayed are not a success.
        if left.lasting():
            end["ok"] = ok = False
            end["message"] = "Some of what AirDriver added is still here. Run the undo again to see what."
        else:
            end["ok"] = ok = True
            end["message"] = "Nothing AirDriver added is left on this system."
    if args.kind == "restart" and ok:
        end["message"] = "The Cardputer is restarting."
    if args.kind == "btoff":
        # The rule being there is the authority, not the exit codes: udev reads
        # a changed rule by itself, so a reload that failed has lost nothing.
        there = w.demo or os.path.exists(plans.bt_rule_path(args.target))
        end["ok"] = ok = bool(there)
        if not there:
            end["message"] = "The rule was not written, so nothing changed."
        elif plan.needs_reboot:
            end["message"] = ("Its Bluetooth half is now off. That takes effect when the "
                              "Cardputer restarts: leave the adapter in.")
        else:
            end["message"] = ("Its Bluetooth half is now off. Unplug the adapter and plug "
                              "it back in for that to take effect.")
    if args.kind == "install" and not w.demo:
        # Verification is the authority on whether it worked, not the exit codes.
        time.sleep(2.0)   # give udev a moment to create the interface
        w2 = World(check_internet=False)
        a = w2.find(args.target)
        if a is not None:
            aj = _adapter_json(w2, a)
            end["assessment"] = aj["assessment"]
            end["verdict"] = aj["assessment"]["verdict"]
            if a.chipset is not None:
                h = verify.check(a.chipset, w2.sysinfo, usb_id=a.usb_id)
                end["health"] = {"verdict": h.verdict, "interface": h.interface,
                                 "module": h.loaded_module,
                                 "messages": device_words(h.messages, w2.device)[:6]}
        else:
            end["verdict"] = "gone"
            end["message"] = "The adapter is no longer plugged in."
    _emit(end)
    return 0 if ok else 1


def _after_restore(w: World, ok: bool) -> "ledger.Ledger":
    """After an undo: keep a record only of what is really still there. Loaded
    modules are not kept: a restart clears them, and there is nothing to delete."""
    if w.demo:
        return ledger.Ledger()
    left = ledger.still_there(ledger.load())
    left.modules = []
    if left.lasting():
        ledger.save(left)
    else:
        ledger.forget()
    return left


_NOT_A_COMMAND = re.compile(
    r"^(set |export |#|if |then\b|else\b|elif |fi\b|for |while |do\b|done\b|\}|[A-Za-z_]+=)")


def _first_command(script: str) -> str:
    """The first line of a step's script that does something: not its
    preamble, a helper it defines, a test or an assignment."""
    inside = False
    for line in script.strip().splitlines():
        l = line.strip()
        if inside:
            inside = l != "}"
            continue
        if l.endswith("() {"):
            inside = True
            continue
        if l and not _NOT_A_COMMAND.match(l):
            return l
    return ""


def _demo_run(plan) -> bool:
    """The simulator's install: every real step, announced, none executed."""
    n = len(plan.steps)
    for i, s in enumerate(plan.steps, 1):
        _emit({"t": "step", "i": i, "n": n, "title": s.title})
        first = _first_command(s.shell or (f"write {s.path}" if s.path else ""))
        if first:
            _emit({"t": "log", "s": f"[demo] would run: {first[:200]}"})
        time.sleep(0.35)
    _emit({"t": "log", "s": "[demo] nothing was executed: this is not a Cardputer Zero."})
    return True


def cmd_radio(args) -> int:
    if not USB_ID.match(args.usb_id):
        _emit({"t": "end", "ok": False, "message": "radio needs a vid:pid"})
        return 2
    w = World(check_internet=False)
    a = w.find(args.usb_id)
    if a is None:
        _emit({"t": "end", "ok": False, "message": f"{args.usb_id} is not plugged in."})
        return 2
    f = w.facts(a)
    if not f.iface_name:
        _emit({"t": "end", "ok": False,
               "message": "This adapter has no interface yet. Install its driver first."})
        return 2
    if w.demo:
        _emit({"t": "end", "ok": False, "demo": True,
               "message": "The radio test needs a real adapter on a real device."})
        return 2
    if _needs_root(w.demo):
        _emit({"t": "end", "ok": False, "code": "needs_root",
               "message": "The radio test needs root; the panel runs it through sudo."})
        return 3
    _emit({"t": "begin", "kind": "radio", "summary": f"Testing {f.iface_name} ({f.iface_driver})",
           "steps": 0, "demo": False})
    onboard = {o.name for o in w.device.onboard}
    _stoppable()
    r = radio.test(f.iface_name, f.iface_driver,
                   lambda s: _emit({"t": "log", "s": s[:240]}), onboard=onboard)
    if r.refused:
        _emit({"t": "end", "ok": False, "refused": True, "message": r.refused})
        return 4
    p = r.proof()
    if p is not None:
        try:
            proofs.record(a.usb_id, p)
        except OSError as exc:
            r.notes.append(f"Could not record the result: {exc}")
    _emit({"t": "end", "ok": r.monitor, "kind": "radio", "monitor": r.monitor,
           "injection": r.injection, "restored": r.restored, "notes": r.notes})
    return 0 if r.monitor else 1


def cmd_drivers(args) -> int:
    if _demo():
        _emit({"t": "drivers", "demo": True, "kernel": D.demo().kernel, "drivers": [],
               "messages": ["No DKMS drivers in the simulator."], "healthy": True})
        return 0
    db = ChipsetDB.load()
    info = system.gather(check_internet=False)
    st = manage.status(db, info)
    _emit({"t": "drivers", "demo": False, "kernel": st.kernel, "healthy": st.healthy,
           "drivers": [{"name": d.dkms.name, "version": d.dkms.version, "loaded": d.loaded,
                        "built_for_running_kernel": d.ok_for_running_kernel,
                        "chipsets": d.chipsets} for d in st.drivers],
           "messages": st.messages})
    return 0


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(prog="airdriver-cz-bridge", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version",
                    version=f"airdriver-cz bridge {__version__} (AirDriver engine {ENGINE_VERSION})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("snapshot")
    p.add_argument("--no-internet", action="store_true", help="skip the connectivity probe")
    p.set_defaults(fn=cmd_snapshot)
    p = sub.add_parser("lookup")
    p.add_argument("query")
    p.set_defaults(fn=cmd_lookup)
    for name, fn in (("plan", cmd_plan), ("run", cmd_run)):
        p = sub.add_parser(name)
        p.add_argument("kind", choices=["install", "tools", "rebuild", "remove", "restore", "btoff", "restart"])
        p.add_argument("target", nargs="?")
        p.add_argument("--build", action="store_true",
                       help="build the out-of-tree driver even if the kernel has one")
        if name == "run":
            p.add_argument("--expect", metavar="DIGEST",
                           help="run only if the plan still has this digest (from 'plan')")
        p.set_defaults(fn=fn)
    p = sub.add_parser("radio")
    p.add_argument("usb_id")
    p.set_defaults(fn=cmd_radio)
    p = sub.add_parser("drivers")
    p.set_defaults(fn=cmd_drivers)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except BrokenPipeError:
        return 0
    except Stopped:
        _emit({"t": "end", "ok": False, "code": "stopped",
               "message": STOPPED_NOTE if args.cmd == "run" else
               ("Stopped. The test tried to put the adapter back in managed mode; "
                "if it is missing from the network list, re-plug it.")})
        return 130
    except Exception as exc:  # noqa: BLE001 - the panel must always get JSON back
        _emit({"t": "end" if args.cmd in ("run", "radio") else "error", "ok": False,
               "message": f"internal error: {type(exc).__name__}: {exc}"})
        return 70
