"""Prove monitor mode and injection on one adapter, and put it back.

The usual recipe is ``airmon-ng check kill`` followed by ``airmon-ng start``.
On this device the first half is the problem: it stops NetworkManager, and
NetworkManager is what keeps the Cardputer's own Wi-Fi connected and its
launcher's network page working. So this test does the narrow thing instead:

1. tell NetworkManager to leave *this one interface* alone
   (``nmcli device set IFACE managed no``),
2. switch it to monitor with ``iw`` and read the mode back from the kernel,
3. run ``aireplay-ng --test`` if aircrack-ng is installed,
4. always put it back: managed type, and NetworkManager managing it again.

The board's own interface is refused before anything runs.
"""

from __future__ import annotations

import os
import re
import select
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from airdriver.core import detector
from airdriver.core.monitor import valid_interface

from .proofs import Proof

Log = Callable[[str], None]


@dataclass
class RadioResult:
    iface: str
    driver: str
    monitor: bool = False
    injection: str = "untested"      # working | no_ap | failed | untested
    refused: str = ""
    restored: bool = True
    notes: list = field(default_factory=list)

    def proof(self) -> Optional[Proof]:
        if self.refused or not self.driver:
            return None
        return Proof(driver=self.driver, monitor=self.monitor, injection=self.injection)


def _run(cmd: list[str], log: Log, timeout: int = 20) -> tuple[int, str]:
    log("$ " + " ".join(cmd))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        log(f"  {cmd[0]} is not installed")
        return 127, ""
    except subprocess.TimeoutExpired:
        log(f"  {cmd[0]} timed out after {timeout}s")
        return 124, ""
    out = (p.stdout + p.stderr).strip()
    for line in out.splitlines()[-12:]:
        log("  " + line)
    return p.returncode, out


#: How long the injection test may run. aireplay-ng says whether injection
#: works within a few seconds, then goes on to test every access point in
#: range one by one, which in a busy place takes minutes.
INJECTION_SECONDS = 60


def _watch(cmd: list[str], log: Log, timeout: float,
           done: Callable[[str], bool]) -> tuple[str, bool]:
    """Run a command, logging what it prints as it prints it, until it ends,
    `done(everything so far)` is true, or the time is up. Returns what it
    printed and whether the time ran out.

    Found on the device: the injection test was killed at its time limit and
    everything it had printed was dropped with it, verdict included. So the
    output is read as it comes and kept whatever ends the run.
    """
    log("$ " + " ".join(cmd))
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL)
    except OSError:
        log(f"  {cmd[0]} is not installed")
        return "", False
    text, pending, timed_out = "", b"", False
    deadline = time.monotonic() + timeout
    try:
        fd = p.stdout.fileno()
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                timed_out = True
                break
            ready, _, _ = select.select([fd], [], [], min(left, 0.5))
            if not ready:
                continue
            chunk = os.read(fd, 4096)
            if not chunk:
                break                      # it ended by itself
            pending += chunk
            *lines, pending = pending.split(b"\n")
            for raw in lines:
                line = raw.decode("utf-8", "replace").rstrip("\r")
                text += line + "\n"
                if line.strip():
                    log("  " + line.strip())
            if done(text):
                break
    finally:
        # Also on a stop from the panel, which arrives here as an exception.
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        p.stdout.close()
    if pending.strip():
        text += pending.decode("utf-8", "replace")
    if timed_out:
        log(f"  stopped after {int(timeout)} s")
    return text.strip(), timed_out


def _line_buffered(cmd: list[str]) -> list[str]:
    """A program writing to a pipe keeps its lines back until it has a
    bufferful; stdbuf makes it hand over each line as it is written."""
    return ["stdbuf", "-oL", "-eL", *cmd] if shutil.which("stdbuf") else cmd


def iface_type(iface: str) -> str:
    """The interface type the kernel reports, read back rather than assumed."""
    try:
        p = subprocess.run(["iw", "dev", iface, "info"], capture_output=True, text=True,
                           timeout=8, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    m = re.search(r"\btype\s+(\w+)", p.stdout)
    return m.group(1) if m else ""


def classify_injection(output: str) -> str:
    """aireplay-ng --test's verdict. 'no_ap' is not a failure: there was nothing to test against."""
    # aireplay prints "Injection is working!" once a broadcast probe it injected
    # draws any response; with nobody in range it prints "No Answer..." and
    # "Found 0 APs", which says nothing either way about the adapter.
    low = output.lower()
    if "injection is working" in low:
        return "working"
    if "found 0 ap" in low or "no answer" in low:
        return "no_ap"
    return "failed" if low.strip() else "untested"


def default_route_ifaces() -> set[str]:
    try:
        lines = open("/proc/net/route").read().splitlines()[1:]
    except OSError:
        return set()
    out = set()
    for line in lines:
        f = line.split()
        if len(f) > 2 and f[1] == "00000000":
            out.add(f[0])
    return out


def test(iface: str, driver: str, log: Log, *, onboard: set[str]) -> RadioResult:
    r = RadioResult(iface=iface, driver=driver)
    if not valid_interface(iface):
        r.refused = f"{iface!r} is not an interface name."
        return r
    if iface in onboard:
        r.refused = (f"{iface} is the Cardputer's own Wi-Fi. Taking it into monitor "
                     "mode would drop the device's network. Refused.")
        return r
    if iface in default_route_ifaces() and len(default_route_ifaces()) == 1:
        r.refused = (f"{iface} is carrying this device's only internet route. "
                     "Connect the board's own Wi-Fi first, then test this adapter.")
        return r
    if not shutil.which("iw"):
        r.refused = "The radio test needs iw. Install the tools from the Device page."
        return r

    nm = bool(shutil.which("nmcli"))
    released = False
    try:
        if nm:
            rc, _ = _run(["nmcli", "device", "set", iface, "managed", "no"], log)
            released = rc == 0
        _run(["ip", "link", "set", iface, "down"], log)
        rc, _ = _run(["iw", "dev", iface, "set", "type", "monitor"], log)
        _run(["ip", "link", "set", iface, "up"], log)
        mode = iface_type(iface)
        log(f"kernel reports {iface} as type '{mode or 'unknown'}'")
        r.monitor = mode == "monitor"
        if not r.monitor:
            r.notes.append(f"{driver} did not accept monitor mode on {iface}.")
        elif shutil.which("aireplay-ng"):
            # Stop at the verdict: what follows it is a tour of every access
            # point in range, which adds nothing to "does injection work".
            out, timed_out = _watch(_line_buffered(["aireplay-ng", "--test", iface]), log,
                                    INJECTION_SECONDS,
                                    lambda text: "injection is working" in text.lower())
            r.injection = classify_injection(out)
            if timed_out and r.injection not in ("working", "no_ap"):
                # Out of time with no verdict is not a failed injection.
                r.injection = "untested"
                r.notes.append(f"The injection test gave no verdict in {INJECTION_SECONDS} "
                               "seconds and was stopped. Try it again.")
            if r.injection == "no_ap":
                r.notes.append("No access point answered, so injection could not be "
                               "tested. Try again near one.")
        else:
            r.notes.append("aircrack-ng is not installed, so injection was not tested.")
    finally:
        _run(["ip", "link", "set", iface, "down"], log)
        _run(["iw", "dev", iface, "set", "type", "managed"], log)
        _run(["ip", "link", "set", iface, "up"], log)
        if released:
            rc, _ = _run(["nmcli", "device", "set", iface, "managed", "yes"], log)
            r.restored = rc == 0
        time.sleep(0.2)
        back = iface_type(iface)
        if back and back != "managed":
            r.restored = False
            r.notes.append(f"{iface} did not return to managed mode (it reports {back}). "
                           "Re-plug the adapter.")
    return r
