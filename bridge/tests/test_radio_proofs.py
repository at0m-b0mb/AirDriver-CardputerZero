"""The radio test's guards and clean-up, and the proof store."""
import json
import os
import tempfile
import unittest
from unittest import mock

from airdriver_cz import proofs, radio


class Injection(unittest.TestCase):
    def test_working(self):
        out = "12:00:00  Trying broadcast probe requests...\n12:00:00  Injection is working!\n12:00:02  Found 2 APs"
        self.assertEqual(radio.classify_injection(out), "working")

    def test_nobody_in_range_is_not_a_failure(self):
        out = "Trying broadcast probe requests...\nNo Answer...\nFound 0 APs"
        self.assertEqual(radio.classify_injection(out), "no_ap")

    def test_error_is_failed_and_silence_is_untested(self):
        self.assertEqual(radio.classify_injection("ioctl(SIOCSIWMODE) failed"), "failed")
        self.assertEqual(radio.classify_injection(""), "untested")


class Guards(unittest.TestCase):
    def test_board_interface_is_refused_before_anything_runs(self):
        with mock.patch.object(radio.subprocess, "run") as run:
            r = radio.test("wlan0", "brcmfmac", lambda s: None, onboard={"wlan0"})
        self.assertIn("own Wi-Fi", r.refused)
        run.assert_not_called()
        self.assertIsNone(r.proof())

    def test_bad_name_is_refused(self):
        r = radio.test("-x", "drv", lambda s: None, onboard=set())
        self.assertTrue(r.refused)

    def test_only_internet_route_is_refused(self):
        with mock.patch.object(radio, "default_route_ifaces", return_value={"wlan1"}):
            r = radio.test("wlan1", "drv", lambda s: None, onboard={"wlan0"})
        self.assertIn("internet route", r.refused)


class Restores(unittest.TestCase):
    """Whatever happens in the middle, the interface goes back and NM gets it back."""

    def _run(self, fail_at=None):
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            if fail_at and fail_at in " ".join(cmd):
                raise RuntimeError("boom")
            out = ""
            if cmd[:2] == ["iw", "dev"] and cmd[-1] == "info":
                out = "Interface wlan1\n\ttype monitor\n" if not any(
                    c[-2:] == ["type", "managed"] for c in calls) else "\ttype managed\n"
            return mock.Mock(returncode=0, stdout=out, stderr="")

        with mock.patch.object(radio.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(radio.shutil, "which", side_effect=lambda t: t != "aireplay-ng"), \
             mock.patch.object(radio, "default_route_ifaces", return_value={"wlan0"}), \
             mock.patch.object(radio.time, "sleep"):
            try:
                r = radio.test("wlan1", "ath9k_htc", lambda s: None, onboard={"wlan0"})
            except RuntimeError:
                r = None
        return r, calls

    def test_happy_path_proves_monitor_and_restores(self):
        r, calls = self._run()
        self.assertTrue(r.monitor)
        self.assertEqual(r.injection, "untested")   # aireplay-ng absent
        self.assertIn(["nmcli", "device", "set", "wlan1", "managed", "no"], calls)
        nm = [c for c in calls if c[:2] == ["nmcli", "device"]]
        self.assertEqual(nm[-1], ["nmcli", "device", "set", "wlan1", "managed", "yes"])
        self.assertIn(["iw", "dev", "wlan1", "set", "type", "managed"], calls)
        self.assertNotIn("check", [w for c in calls for w in c])
        self.assertTrue(all("wlan0" not in c for c in calls))

    def test_restore_runs_even_when_the_middle_fails(self):
        _r, calls = self._run(fail_at="set type monitor")
        self.assertIn(["iw", "dev", "wlan1", "set", "type", "managed"], calls)
        self.assertIn(["nmcli", "device", "set", "wlan1", "managed", "yes"], calls)


class ProofStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "sub", "proofs.json")

    def test_round_trip_and_world_readable(self):
        proofs.record("0cf3:9271", proofs.Proof("ath9k_htc", True, "working"), self.path)
        got = proofs.load(self.path)["0cf3:9271"]
        self.assertEqual((got.driver, got.monitor, got.injection), ("ath9k_htc", True, "working"))
        self.assertTrue(got.at)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o644)

    def test_bad_ids_are_refused_and_ignored(self):
        with self.assertRaises(ValueError):
            proofs.record("../x", proofs.Proof("d", True), self.path)
        os.makedirs(os.path.dirname(self.path))
        json.dump({"nope": {"driver": "x"}, "0bda:8812": {"driver": "d", "injection": "rm -rf"}},
                  open(self.path, "w"))
        loaded = proofs.load(self.path)
        self.assertEqual(list(loaded), ["0bda:8812"])
        self.assertEqual(loaded["0bda:8812"].injection, "untested")

    def test_valid_only_for_the_same_driver(self):
        p = proofs.Proof("rtw88_8812au", True)
        self.assertTrue(p.valid_for("rtw88-8812au"))
        self.assertFalse(p.valid_for("rtl88XXau"))
        self.assertFalse(p.valid_for(""))

    def test_garbage_file_is_empty_not_a_crash(self):
        os.makedirs(os.path.dirname(self.path))
        open(self.path, "w").write("{not json")
        self.assertEqual(proofs.load(self.path), {})


if __name__ == "__main__":
    unittest.main()
