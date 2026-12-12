"""The real bridge, slow to answer `plan`, for tests/flows.sh.

On the Cardputer Zero a plan takes a second or two to come back (a Python
start on one small core), which is long enough for a second key. On a
development machine it takes a tenth of that, so the flow tests put the
second back.
"""
import os
import runpy
import sys
import time

REAL = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "..", "..", "bridge", "run.py"))
if len(sys.argv) > 1 and sys.argv[1] == "plan":
    time.sleep(1.0)
sys.argv[0] = REAL
runpy.run_path(REAL, run_name="__main__")
