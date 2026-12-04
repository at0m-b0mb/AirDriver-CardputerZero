"""The bridge's JSON contract with the panel, run as a real subprocess."""
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.join(os.path.dirname(HERE), "run.py")
DEMO = not os.path.isdir("/sys/bus")


def bridge(*args, env=None):
    p = subprocess.run([sys.executable, "-I", RUN, *args], capture_output=True, text=True,
                       timeout=60, env=env)
    lines = [json.loads(l) for l in p.stdout.splitlines() if l.strip()]
    return p.returncode, lines, p.stderr


class Contract(unittest.TestCase):
    def test_every_line_is_json_and_stderr_is_quiet(self):
        rc, lines, err = bridge("snapshot", "--no-internet")
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(lines), 1)
        self.assertEqual(err.strip(), "")

    def test_snapshot_shape(self):
        _rc, (s,), _ = bridge("snapshot", "--no-internet")
        for key in ("bridge", "engine", "demo", "kernel_table", "device", "adapters", "db"):
            self.assertIn(key, s)
        for a in s["adapters"]:
            self.assertIn(a["assessment"]["verdict"],
                          ("working", "load", "firmware", "build", "contested", "unsupported"))
            self.assertEqual(len(a["assessment"]["stages"]), 6)
        # No hardware addresses: nothing in a snapshot identifies the radio.
        self.assertIsNone(re.search(r"(?i)\b[0-9a-f]{2}(:[0-9a-f]{2}){5}\b", json.dumps(s)))

    def test_bad_ids_are_refused_as_json(self):
        rc, (e,), _ = bridge("plan", "install", "nope; rm -rf /")
        self.assertEqual(rc, 2)
        self.assertEqual(e["t"], "error")
        rc, (e,), _ = bridge("run", "remove", "../../etc")
        self.assertEqual(e["t"], "end")
        self.assertFalse(e["ok"])

    def test_lookup_by_id_and_by_name(self):
        _rc, (l,), _ = bridge("lookup", "0cf3:9271")
        self.assertEqual(l["matches"][0]["id"], "ar9271")
        self.assertEqual(l["kernel_claims"][0]["module"], "ath9k_htc")
        _rc, (l,), _ = bridge("lookup", "AWUS036ACH")
        self.assertIn("rtl8812au", [m["id"] for m in l["matches"]])


@unittest.skipUnless(DEMO, "demo flows only exist where there is no sysfs")
class DemoFlows(unittest.TestCase):
    def test_plan_for_a_demo_adapter(self):
        _rc, (p,), _ = bridge("plan", "install", "0cf3:9271")
        self.assertEqual(p["t"], "plan")
        self.assertTrue(p["runnable"])
        self.assertTrue(p["demo"])

    def test_demo_run_streams_steps_and_executes_nothing(self):
        rc, lines, _ = bridge("run", "install", "0cf3:9271")
        self.assertEqual(rc, 0)
        self.assertEqual(lines[0]["t"], "begin")
        self.assertEqual(lines[-1]["t"], "end")
        steps = [l for l in lines if l["t"] == "step"]
        self.assertEqual(len(steps), lines[0]["steps"])
        self.assertTrue(all(l["s"].startswith("[demo]") for l in lines if l["t"] == "log"))

    def test_radio_refuses_in_the_simulator(self):
        _rc, lines, _ = bridge("radio", "0cf3:9271")
        self.assertFalse(lines[-1]["ok"])


if __name__ == "__main__":
    unittest.main()


class LookupKernelHere(unittest.TestCase):
    def test_each_match_says_what_this_kernel_would_bind(self):
        _rc, (l,), _ = bridge("lookup", "0bda:8812")
        self.assertTrue(l["by_id"])
        self.assertEqual(l["matches"][0]["kernel_here"], "rtw88_8812au")
        _rc, (l,), _ = bridge("lookup", "8812au")
        self.assertFalse(l["by_id"])
        self.assertTrue(all("kernel_here" in m for m in l["matches"]))


@unittest.skipUnless(DEMO and hasattr(os, "killpg"), "demo run needs a host without sysfs")
class Stop(unittest.TestCase):
    def test_sigterm_ends_the_run_with_a_stopped_event(self):
        import signal
        import time
        p = subprocess.Popen([sys.executable, "-I", RUN, "run", "install", "0bda:8812"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             start_new_session=True)
        try:
            first = p.stdout.readline()      # begin
            self.assertEqual(json.loads(first)["t"], "begin")
            time.sleep(0.2)
            p.send_signal(signal.SIGTERM)
            out, err = p.communicate(timeout=20)
        finally:
            if p.poll() is None:
                p.kill()
        lines = [json.loads(l) for l in out.splitlines() if l.strip()]
        self.assertEqual(lines[-1]["t"], "end", err)
        self.assertFalse(lines[-1]["ok"])
        self.assertEqual(lines[-1]["code"], "stopped")
        self.assertIn("dpkg --configure -a", lines[-1]["message"])
        self.assertEqual(p.returncode, 130)
