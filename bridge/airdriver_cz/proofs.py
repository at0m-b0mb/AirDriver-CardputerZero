"""What this device has actually proven about an adapter.

The chipset database says what a chip *can* do. A proof says what this
adapter *did*, here, with a named driver: it went into monitor mode, and
aireplay-ng's self-test did or did not see injection work. A proof only counts
while the same driver is bound, because a proof made with the in-kernel driver
says nothing about the out-of-tree one that replaced it.

Proofs are written by the root-run radio test and read by the unprivileged
panel, so the file is root-owned and world-readable, and holds nothing more
sensitive than a USB id, a module name and a timestamp.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from typing import Optional

DEFAULT_PATH = "/var/lib/airdriver-cz/proofs.json"
INJECTION_RESULTS = ("working", "no_ap", "failed", "untested")
_USB_ID = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{4}$")


def path() -> str:
    return os.environ.get("AIRDRIVER_CZ_PROOFS", DEFAULT_PATH)


@dataclass
class Proof:
    driver: str
    monitor: bool
    injection: str = "untested"   # one of INJECTION_RESULTS
    at: str = ""

    def valid_for(self, driver: Optional[str]) -> bool:
        if not driver:
            return False
        return self.driver.replace("-", "_").lower() == driver.replace("-", "_").lower()


def load(p: Optional[str] = None) -> dict[str, Proof]:
    p = p or path()
    try:
        raw = json.loads(open(p).read())
    except (OSError, ValueError):
        return {}
    out = {}
    if not isinstance(raw, dict):
        return out
    for uid, v in raw.items():
        if not (isinstance(uid, str) and _USB_ID.match(uid) and isinstance(v, dict)):
            continue
        inj = v.get("injection", "untested")
        out[uid] = Proof(driver=str(v.get("driver", ""))[:64],
                         monitor=bool(v.get("monitor", False)),
                         injection=inj if inj in INJECTION_RESULTS else "untested",
                         at=str(v.get("at", ""))[:32])
    return out


def record(usb_id: str, proof: Proof, p: Optional[str] = None) -> None:
    if not _USB_ID.match(usb_id):
        raise ValueError(f"not a usb id: {usb_id!r}")
    p = p or path()
    proof.at = proof.at or datetime.datetime.now().replace(microsecond=0).isoformat()
    data = {k: asdict(v) for k, v in load(p).items()}
    data[usb_id] = asdict(proof)
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p) or ".", prefix=".proofs.")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
