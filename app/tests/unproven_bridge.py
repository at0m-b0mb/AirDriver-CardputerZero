"""The real bridge, whose install ends the way the device's did on 2026-12-12:
every step ran, and the adapter still has no interface. For tests/flows.sh.
"""
import json
import os
import runpy
import subprocess
import sys

REAL = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "..", "..", "bridge", "run.py"))
if len(sys.argv) > 1 and sys.argv[1] == "run":
    p = subprocess.run([sys.executable, "-I", REAL, *sys.argv[1:]], capture_output=True, text=True)
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("t") == "end" and ev.get("ok"):
            ev["verdict"] = "failing"
            ev["assessment"] = {"verdict": "failing", "headline": "Driver cannot start it"}
        print(json.dumps(ev), flush=True)
    sys.exit(p.returncode)
sys.argv[0] = REAL
runpy.run_path(REAL, run_name="__main__")
