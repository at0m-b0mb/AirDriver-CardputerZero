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
                          ("working", "starting", "failing", "load", "firmware", "build",
                           "contested", "unsupported"))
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


class WhatReachesTheScreen(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.dirname(HERE))
        from airdriver_cz import cli, device
        self.cli, self.device = cli, device

    def test_hardware_addresses_are_masked(self):
        line = "wlan1   UP   00:C0:CA:12:34:56 <BROADCAST,MULTICAST,UP,LOWER_UP>"
        out = self.cli.mask_addresses(line)
        self.assertNotIn("00:C0:CA", out)
        self.assertIn("xx:xx:xx:xx:xx:xx <BROADCAST", out)
        self.assertEqual(self.cli.mask_addresses("0bda:8812 at 12:34"), "0bda:8812 at 12:34")

    def test_health_notes_read_for_this_device(self):
        cz = self.device.demo()
        notes = ["Module 'mt7921u' is loaded but no interface appeared yet.",
                 "Unplug and re-plug the adapter, then run:  airdriver scan",
                 "If it still doesn't show, try a different USB port (use USB 2.0 / a powered "
                 "hub for high-power cards like the AWUS1900).",
                 "", "Recent kernel log (dmesg):",
                 "  [Sat] mt7921u 1-1.2:1.3: Failed to get patch semaphore",
                 "  [Sat] mt7921u 1-1.2:1.3: Failed to get patch semaphore"]
        out = self.cli.device_words(notes, cz)
        text = "\n".join(out)
        self.assertNotIn("airdriver scan", text)
        self.assertNotIn("different USB port", text)
        self.assertNotIn("AWUS1900", text)
        self.assertIn("Unplug and re-plug the adapter. The list updates by itself.", out)
        self.assertTrue(any("powered USB hub" in m for m in out))
        self.assertEqual(text.count("Failed to get patch semaphore"), 1)   # said once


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

    def test_the_port_off_state_has_no_adapters_and_says_so(self):
        env = dict(os.environ, AIRDRIVER_CZ_DEMO_PORT="off")
        _rc, (s,), _ = bridge("snapshot", "--no-internet", env=env)
        self.assertEqual(s["adapters"], [])
        self.assertIs(s["device"]["usb_a_on"], False)
        env["AIRDRIVER_CZ_DEMO_PORT"] = "empty"
        _rc, (s,), _ = bridge("snapshot", "--no-internet", env=env)
        self.assertEqual(s["adapters"], [])
        self.assertIs(s["device"]["usb_a_on"], True)
        _rc, (s,), _ = bridge("snapshot", "--no-internet")
        self.assertTrue(s["adapters"])
        self.assertIs(s["device"]["usb_a_on"], True)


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


@unittest.skipUnless(DEMO, "the demo adapters need a host without sysfs")
class WhatWasReviewedIsWhatRuns(unittest.TestCase):
    def test_a_plan_carries_a_digest_and_the_run_accepts_it(self):
        _, plan, _ = bridge("plan", "install", "0bda:8812")
        digest = plan[0]["digest"]
        self.assertRegex(digest, r"^[0-9a-f]{16}$")
        rc, lines, err = bridge("run", "install", "0bda:8812", "--expect", digest)
        self.assertEqual(rc, 0, err)
        self.assertEqual(lines[0]["t"], "begin")
        self.assertTrue(lines[-1]["ok"])

    def test_a_different_plan_is_refused_before_anything_runs(self):
        # The digest of the load plan, handed to a build: not what was reviewed.
        _, plan, _ = bridge("plan", "install", "0bda:8812")
        rc, lines, err = bridge("run", "install", "0bda:8812", "--build",
                                "--expect", plan[0]["digest"])
        self.assertEqual(rc, 4, err)
        self.assertEqual(len(lines), 1, "nothing may be announced or run")
        self.assertEqual(lines[0]["t"], "end")
        self.assertFalse(lines[0]["ok"])
        self.assertTrue(lines[0]["refused"])
        self.assertEqual(lines[0]["code"], "plan_changed")

    def test_the_digest_names_what_runs_not_how_it_is_described(self):
        _, load, _ = bridge("plan", "install", "0bda:8812")
        _, again, _ = bridge("plan", "install", "0bda:8812")
        _, build, _ = bridge("plan", "install", "0bda:8812", "--build")
        self.assertEqual(load[0]["digest"], again[0]["digest"])
        self.assertNotEqual(load[0]["digest"], build[0]["digest"])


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


STOP_IN_A_STEP = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
from airdriver.core.installer import Executor, InstallPlan, Step
from airdriver.core.system import SystemInfo
from airdriver_cz import cli

marker = sys.argv[2]
plan = InstallPlan(adapter=None, chipset=None, method="test", summary="two steps",
                   needs_reboot=False)
plan.steps.append(Step(title="an optional step that takes a while",
                       shell="echo started; sleep 30", optional=True))
plan.steps.append(Step(title="the step that must not run", shell="touch " + marker))
info = SystemInfo(os="Linux", is_linux=True, distro_id="debian", distro_name="test",
                  is_debian_based=True, arch="aarch64", kernel_release="test",
                  headers_installed=True, build_tools=True, secure_boot="off",
                  has_internet=True)
cli._stoppable()
try:
    Executor(info, dry_run=False).run(plan, log=lambda s: print(s, flush=True))
except cli.Stopped:
    print("STOPPED", flush=True)
    sys.exit(130)
print("RAN TO THE END", flush=True)
"""


@unittest.skipUnless(hasattr(os, "killpg"), "needs process groups")
class StopInsideAStep(unittest.TestCase):
    """A stop that lands in an optional step ends the run.

    The executor forgives a failing optional step and goes on to the next
    one. A stop must not be forgiven the same way: found under real sudo,
    where stopping during 'apt-get update' let the install that followed run
    to the end, unstoppable.
    """

    def test_a_stop_in_an_optional_step_does_not_reach_the_next_step(self):
        import signal
        import tempfile
        import time
        with tempfile.TemporaryDirectory() as d:
            marker = os.path.join(d, "ran")
            p = subprocess.Popen([sys.executable, "-I", "-c", STOP_IN_A_STEP,
                                  os.path.dirname(RUN), marker],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 start_new_session=True)
            try:
                for line in p.stdout:
                    if "started" in line:
                        break
                time.sleep(0.2)
                began = time.monotonic()
                p.send_signal(signal.SIGTERM)
                out, err = p.communicate(timeout=20)
            finally:
                if p.poll() is None:
                    p.kill()
            self.assertIn("STOPPED", out, err)
            self.assertNotIn("RAN TO THE END", out)
            self.assertEqual(p.returncode, 130, err)
            self.assertFalse(os.path.exists(marker), "the next step ran after the stop")
            self.assertLess(time.monotonic() - began, 10)

    def test_stopped_is_not_an_ordinary_exception(self):
        sys.path.insert(0, os.path.dirname(RUN))
        try:
            from airdriver_cz import cli
        finally:
            sys.path.pop(0)
        self.assertFalse(issubclass(cli.Stopped, Exception))


@unittest.skipUnless(DEMO, "the simulator's sample ledger")
class UndoOverTheBridge(unittest.TestCase):
    def test_the_snapshot_says_what_was_added(self):
        _rc, (s,), _ = bridge("snapshot", "--no-internet")
        self.assertEqual(s["added"]["packages"], 5)
        self.assertTrue(s["added"]["lasting"])
        env = dict(os.environ, AIRDRIVER_CZ_DEMO_ADDED="none")
        _rc, (s,), _ = bridge("snapshot", "--no-internet", env=env)
        self.assertFalse(s["added"]["lasting"])

    def test_the_plan_and_the_run_agree(self):
        _rc, (p,), _ = bridge("plan", "restore")
        self.assertTrue(p["runnable"])
        self.assertEqual(p["method"], "restore")
        rc, lines, _ = bridge("run", "restore", "--expect", p["digest"])
        self.assertEqual(rc, 0)
        self.assertTrue(lines[-1]["ok"])
        self.assertFalse(lines[-1]["left"]["lasting"])
        rc, lines, _ = bridge("run", "restore", "--expect", "0" * 16)
        self.assertEqual(lines[-1]["code"], "plan_changed")

    def test_nothing_added_is_not_runnable(self):
        env = dict(os.environ, AIRDRIVER_CZ_DEMO_ADDED="none")
        _rc, (p,), _ = bridge("plan", "restore", env=env)
        self.assertFalse(p["runnable"])


class WhatTheDemoSaysItWouldRun(unittest.TestCase):
    def test_it_names_the_command_not_the_scripts_preamble(self):
        from airdriver_cz import cli
        script = ("set -e\nexport LC_ALL=C\n# why\nothers() {\n  apt-get -s purge \"$@\"\n}\n"
                  "EXTRA=\"$(others iw)\"\nif [ -z \"$EXTRA\" ]; then\n  apt-get purge -y iw\nfi\n")
        self.assertEqual(cli._first_command(script), "apt-get purge -y iw")
        self.assertEqual(cli._first_command("depmod -a"), "depmod -a")
        self.assertEqual(cli._first_command(""), "")


@unittest.skipUnless(DEMO, "demo flows only exist where there is no sysfs")
class TheStuckPortOverTheBridge(unittest.TestCase):
    ENV = dict(os.environ, AIRDRIVER_CZ_DEMO_STUCK="1")

    def test_the_snapshot_says_stuck_and_offers_the_bluetooth_half(self):
        _rc, (s,), _ = bridge("snapshot", "--no-internet", env=self.ENV)
        self.assertGreater(s["device"]["usb_fault"], 0)
        (a,) = s["adapters"]
        self.assertEqual(a["usb_id"], "0e8d:7961")
        self.assertEqual(a["assessment"]["verdict"], "stuck")
        self.assertTrue(a["assessment"]["can_bt_off"])
        self.assertFalse(a["assessment"]["can_install"])

    def test_without_the_fault_nothing_says_stuck(self):
        _rc, (s,), _ = bridge("snapshot", "--no-internet")
        self.assertEqual(s["device"]["usb_fault"], 0)
        self.assertFalse(any(a["assessment"]["verdict"] == "stuck" for a in s["adapters"]))
        self.assertFalse(any(a["assessment"]["can_bt_off"] for a in s["adapters"]))

    def test_the_plan_is_reviewed_and_the_run_needs_what_was_reviewed(self):
        _rc, (p,), _ = bridge("plan", "btoff", "0e8d:7961", env=self.ENV)
        self.assertTrue(p["runnable"], p)
        self.assertTrue(p["needs_reboot"])
        self.assertEqual(p["method"], "bt_off")
        rc, lines, _ = bridge("run", "btoff", "0e8d:7961", "--expect", p["digest"], env=self.ENV)
        self.assertEqual(rc, 0)
        self.assertTrue(lines[-1]["ok"])
        self.assertTrue(lines[-1]["needs_reboot"])
        self.assertIn("restart", lines[-1]["message"])
        _rc, lines, _ = bridge("run", "btoff", "0e8d:7961", "--expect", "0" * 16, env=self.ENV)
        self.assertFalse(lines[-1]["ok"])

    def test_an_adapter_without_a_bluetooth_half_has_nothing_to_run(self):
        _rc, (p,), _ = bridge("plan", "btoff", "0cf3:9271")
        self.assertFalse(p["runnable"])

    def test_the_target_must_be_a_vid_pid_that_is_plugged_in(self):
        for bad in ("mt7921u", "0e8d:7961; id", "../../etc"):
            _rc, lines, _ = bridge("plan", "btoff", bad, env=self.ENV)
            self.assertEqual(lines[-1]["t"], "error", bad)
        _rc, lines, _ = bridge("plan", "btoff", "0bda:8812", env=self.ENV)   # not plugged in
        self.assertEqual(lines[-1]["t"], "error")


@unittest.skipUnless(DEMO, "demo flows only exist where there is no sysfs")
class RestartOverTheBridge(unittest.TestCase):
    def test_the_plan_is_reviewed_and_the_run_needs_what_was_reviewed(self):
        _rc, (p,), _ = bridge("plan", "restart")
        self.assertTrue(p["runnable"], p)
        self.assertEqual(p["method"], "restart")
        self.assertFalse(p["needs_reboot"])
        self.assertEqual([s["cmd"] for s in p["steps"]], ["systemctl reboot"])
        _rc, lines, _ = bridge("run", "restart", "--expect", "0" * 16)
        self.assertFalse(lines[-1]["ok"])
        self.assertEqual(lines[-1]["code"], "plan_changed")
        rc, lines, _ = bridge("run", "restart", "--expect", p["digest"])
        self.assertEqual(rc, 0)
        self.assertTrue(lines[-1]["ok"])
        self.assertIn("restarting", lines[-1]["message"])
        self.assertTrue(all(l["s"].startswith("[demo]") for l in lines if l["t"] == "log"))

    def test_a_restart_takes_no_picture_of_the_system(self):
        sys.path.insert(0, os.path.dirname(HERE))
        from airdriver_cz import cli
        self.assertIn("restart", cli.UNLEDGERED)
        self.assertIn("restore", cli.UNLEDGERED)
        self.assertNotIn("btoff", cli.UNLEDGERED)
        self.assertNotIn("install", cli.UNLEDGERED)

    def test_stuck_with_the_half_already_off_offers_nothing_but_the_restart(self):
        env = dict(os.environ, AIRDRIVER_CZ_DEMO_STUCK="btoff")
        _rc, (s,), _ = bridge("snapshot", "--no-internet", env=env)
        (a,) = s["adapters"]
        self.assertEqual(a["assessment"]["verdict"], "stuck")
        self.assertFalse(a["assessment"]["can_bt_off"])
        self.assertFalse(a["assessment"]["can_install"])
        self.assertIn("restart", a["assessment"]["detail"])
