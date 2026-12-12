"""The record of what AirDriver added, and that undo can only remove that."""
import base64
import json
import os
import subprocess
import tempfile
import unittest

from airdriver_cz import ledger as L


def b64(text):
    return base64.b64encode(text.encode()).decode()


def pic(**kw):
    return L.Picture(**kw)


NOTHING_OWNED = lambda paths: set()   # noqa: E731

BEFORE = pic(packages={"python3": "3.13", "libc6": "2.41-1"},
             dkms=[], modules=["brcmfmac", "cfg80211"],
             files=["/etc/modprobe.d/raspi-blacklist.conf", "/usr/lib/firmware/a.bin"],
             dirs=["/usr/src/linux-headers-6.18"],
             config={"/etc/modprobe.d/raspi-blacklist.conf": b64("blacklist x\n")})
AFTER = pic(packages={"python3": "3.13", "libc6": "2.41-2", "dkms": "3.0", "bc": "1.07"},
            dkms=["rtl88x2bu/5.13.1"], modules=["brcmfmac", "cfg80211", "88x2bu", "mac80211"],
            files=["/etc/modprobe.d/raspi-blacklist.conf", "/usr/lib/firmware/a.bin",
                   "/etc/modprobe.d/airdriver-blacklist.conf",
                   "/usr/lib/firmware/rtw88/new.bin",
                   "/usr/lib/modules/6.18/updates/dkms/88x2bu.ko.xz"],
            dirs=["/usr/src/linux-headers-6.18", "/usr/src/rtl88x2bu-5.13.1", "/usr/src/dkms-owned"],
            config={"/etc/modprobe.d/raspi-blacklist.conf": b64("blacklist x\nblacklist y\n"),
                    "/etc/modprobe.d/airdriver-blacklist.conf": b64("blacklist rtw88\n")})


class WhatARunAdded(unittest.TestCase):
    def setUp(self):
        owned = lambda paths: {p for p in paths if p in ("/usr/lib/firmware/rtw88/new.bin",   # noqa: E731
                                                         "/usr/src/dkms-owned")}
        self.led = L.difference(BEFORE, AFTER, owned=owned)

    def test_only_packages_that_were_not_there_before(self):
        self.assertEqual(self.led.packages, ["bc", "dkms"])
        self.assertNotIn("python3", self.led.packages)

    def test_an_updated_package_is_noted_and_not_removed(self):
        self.assertEqual(self.led.upgraded, [["libc6", "2.41-1", "2.41-2"]])
        self.assertNotIn("libc6", self.led.packages)

    def test_drivers_modules_and_new_files(self):
        self.assertEqual(self.led.dkms, ["rtl88x2bu/5.13.1"])
        self.assertEqual(self.led.modules, ["88x2bu", "mac80211"])
        self.assertIn("/etc/modprobe.d/airdriver-blacklist.conf", self.led.files)
        self.assertIn("/usr/lib/modules/6.18/updates/dkms/88x2bu.ko.xz", self.led.files)
        self.assertEqual(self.led.dirs, ["/usr/src/rtl88x2bu-5.13.1"])

    def test_a_file_a_package_owns_is_left_to_the_package(self):
        self.assertNotIn("/usr/lib/firmware/rtw88/new.bin", self.led.files)
        self.assertNotIn("/usr/src/dkms-owned", self.led.dirs)

    def test_a_changed_setting_keeps_what_it_held_before(self):
        self.assertEqual(self.led.config, {"/etc/modprobe.d/raspi-blacklist.conf": b64("blacklist x\n")})

    def test_a_deleted_setting_is_kept_too(self):
        after = pic(config={})
        led = L.difference(BEFORE, after, owned=NOTHING_OWNED)
        self.assertIn("/etc/modprobe.d/raspi-blacklist.conf", led.config)

    def test_nothing_changed_is_an_empty_ledger(self):
        led = L.difference(BEFORE, BEFORE, owned=NOTHING_OWNED)
        self.assertTrue(led.empty())
        self.assertFalse(led.lasting())


class OverSeveralRuns(unittest.TestCase):
    def test_the_first_picture_of_a_setting_wins(self):
        one = L.Ledger(config={"/etc/modprobe.d/a.conf": b64("original\n")})
        two = L.Ledger(config={"/etc/modprobe.d/a.conf": b64("after run one\n")})
        self.assertEqual(L.merge(one, two).config["/etc/modprobe.d/a.conf"], b64("original\n"))

    def test_a_file_airdriver_created_has_no_before(self):
        one = L.Ledger(files=["/etc/modprobe.d/airdriver-blacklist.conf"])
        two = L.Ledger(config={"/etc/modprobe.d/airdriver-blacklist.conf": b64("run one's text\n")})
        merged = L.merge(one, two)
        self.assertEqual(merged.config, {})
        self.assertEqual(merged.files, ["/etc/modprobe.d/airdriver-blacklist.conf"])

    def test_additions_add_up(self):
        merged = L.merge(L.Ledger(packages=["iw"], runs=[{"at": "1", "kind": "tools", "target": ""}]),
                         L.Ledger(packages=["dkms", "iw"], dkms=["a/1"],
                                  runs=[{"at": "2", "kind": "install", "target": "0bda:8812"}]))
        self.assertEqual(merged.packages, ["dkms", "iw"])
        self.assertEqual(len(merged.runs), 2)


class OnlyWhatItShouldHold(unittest.TestCase):
    """The ledger names what undo deletes. Whatever is in the file, only
    package names and paths in the places an install writes to get through."""

    def test_paths_outside_the_install_places_are_dropped(self):
        led = L.Ledger.from_json({
            "files": ["/etc/passwd", "/etc/modprobe.d/../passwd", "/etc/modprobe.d/ok.conf",
                      "/etc/modprobe.d/", "relative.conf", "/home/user/x", "/usr/lib/firmware/x.bin",
                      "/etc/modprobe.d/a\nb", 7],
            "dirs": ["/usr/src", "/usr/src/ok-1.0", "/usr/src/a/b", "/", "/var/lib/dkms/ok", "/usr"],
        })
        self.assertEqual(led.files, ["/etc/modprobe.d/ok.conf", "/usr/lib/firmware/x.bin"])
        self.assertEqual(led.dirs, ["/usr/src/ok-1.0", "/var/lib/dkms/ok"])

    def test_names_that_are_not_names_are_dropped(self):
        led = L.Ledger.from_json({
            "packages": ["iw", "iw; rm -rf /", "-y", "$(reboot)", "Uppercase", "lib+ok"],
            "dkms": ["ok/1.0", "../../etc/1", "a b/1", "noversion"],
            "modules": ["mt7921u", "x; y", "88x2bu"],
            "config": {"/etc/modprobe.d/a.conf": "!!not base64!!", "/etc/passwd": b64("x"),
                       "/etc/modprobe.d/b.conf": b64("fine\n")},
        })
        self.assertEqual(led.packages, ["iw", "lib+ok"])
        self.assertEqual(led.dkms, ["ok/1.0"])
        self.assertEqual(led.modules, ["88x2bu", "mt7921u"])
        self.assertEqual(list(led.config), ["/etc/modprobe.d/b.conf"])

    def test_garbage_is_an_empty_ledger(self):
        for raw in (None, [], "x", {"packages": "iw"}):
            self.assertTrue(L.Ledger.from_json(raw).empty())


class AcrossARun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state")

    def tearDown(self):
        self.tmp.cleanup()

    def names(self):
        return sorted(os.listdir(self.state)) if os.path.isdir(self.state) else []

    def test_a_finished_run_is_written_down(self):
        L.begin("install", "0bda:8812", self.state, now=lambda: BEFORE, owned=NOTHING_OWNED)
        self.assertEqual(self.names(), ["pending.json"])
        led = L.settle(self.state, now=lambda: AFTER, owned=NOTHING_OWNED)
        self.assertEqual(self.names(), ["ledger.json", "undo.sh"])
        self.assertEqual(led.packages, ["bc", "dkms"])
        self.assertFalse(led.interrupted)
        again = L.load(self.state)
        self.assertEqual(again.packages, ["bc", "dkms"])
        self.assertEqual(again.runs[-1]["kind"], "install")
        self.assertEqual(oct(os.stat(os.path.join(self.state, "ledger.json")).st_mode & 0o777), "0o644")

    def test_a_run_that_changed_nothing_leaves_nothing(self):
        L.begin("install", "0bda:8812", self.state, now=lambda: BEFORE, owned=NOTHING_OWNED)
        L.settle(self.state, now=lambda: BEFORE, owned=NOTHING_OWNED)
        self.assertEqual(self.names(), [])
        self.assertFalse(os.path.isdir(self.state))

    def test_a_killed_run_is_settled_by_the_next_one(self):
        L.begin("install", "0bda:8812", self.state, now=lambda: BEFORE, owned=NOTHING_OWNED)
        # killed here: no settle. The panel, without root, already sees it:
        seen = L.effective(self.state, now=lambda: AFTER, owned=NOTHING_OWNED)
        self.assertEqual(seen.packages, ["bc", "dkms"])
        self.assertTrue(seen.interrupted)
        self.assertEqual(self.names(), ["pending.json"])          # reading wrote nothing
        self.assertFalse(L.effective(self.state, now=lambda: BEFORE, owned=NOTHING_OWNED).interrupted)
        # the next run, as root, writes it down before taking its own picture
        L.begin("tools", None, self.state, now=lambda: AFTER, owned=NOTHING_OWNED)
        self.assertEqual(L.load(self.state).packages, ["bc", "dkms"])
        self.assertTrue(L.load(self.state).interrupted)
        L.settle(self.state, now=lambda: AFTER, owned=NOTHING_OWNED)
        self.assertEqual(L.load(self.state).packages, ["bc", "dkms"])
        self.assertEqual(self.names(), ["ledger.json", "undo.sh"])

    def test_forgetting_removes_every_record_and_the_directory(self):
        L.begin("install", "0bda:8812", self.state, now=lambda: BEFORE, owned=NOTHING_OWNED)
        L.settle(self.state, now=lambda: AFTER, owned=NOTHING_OWNED)
        open(os.path.join(self.state, "proofs.json"), "w").write("{}")
        L.forget(self.state)
        self.assertFalse(os.path.exists(self.state))

    def test_a_stray_file_keeps_the_directory(self):
        os.makedirs(self.state)
        open(os.path.join(self.state, "someone-elses"), "w").write("x")
        L.forget(self.state)
        self.assertEqual(self.names(), ["someone-elses"])


class WhatIsStillThere(unittest.TestCase):
    def test_things_already_gone_are_not_listed(self):
        led = L.Ledger(packages=["iw", "dkms"], modules=["88x2bu", "mt7921u"],
                       files=["/etc/modprobe.d/airdriver-no-such-file.conf"],
                       dirs=["/usr/src/airdriver-no-such-dir-1.0"], dkms=["nosuch/1.0"])
        left = L.still_there(led, packages={"iw": "6.9"}, modules=["mt7921u"])
        self.assertEqual(left.packages, ["iw"])
        self.assertEqual(left.modules, ["mt7921u"])
        self.assertEqual(left.files, [])
        self.assertEqual(left.dirs, [])
        self.assertEqual(left.dkms, [])

    def test_summary_counts(self):
        s = L.summary(L.Ledger(packages=["a1", "b1"], dkms=["x/1"], files=["/etc/modprobe.d/f"],
                               dirs=["/usr/src/d"], modules=["m"]))
        self.assertEqual((s["packages"], s["drivers"], s["files"], s["modules"]), (2, 1, 2, 1))
        self.assertTrue(s["lasting"])
        self.assertFalse(L.summary(L.Ledger(modules=["m"]))["lasting"])


class ThePurgeScript(unittest.TestCase):
    def setUp(self):
        self.led = L.Ledger(packages=["dkms", "iw"], dkms=["rtl88x2bu/5.13.1", "packaged/2.0"],
                            files=["/etc/modprobe.d/airdriver-blacklist.conf"],
                            # (its own driver's tree: goes even while packages remain)
                            dirs=["/usr/src/rtl88x2bu-5.13.1"],
                            config={"/etc/modprobe.d/a.conf": b64("it's original\n")})
        self.text = L.undo_script(self.led, owned=lambda paths: {"/usr/src/packaged-2.0"} & set(paths))

    def test_it_is_a_shell_script_that_parses(self):
        self.assertTrue(self.text.startswith("#!/bin/sh\n"))
        p = subprocess.run(["sh", "-n"], input=self.text, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_every_command_names_its_target_in_full(self):
        self.assertIn("rm -f -- /etc/modprobe.d/airdriver-blacklist.conf\n", self.text)
        self.assertIn("rm -rf -- /usr/src/rtl88x2bu-5.13.1\n", self.text)
        self.assertIn("dkms remove rtl88x2bu/5.13.1 --all", self.text)
        for line in self.text.splitlines():
            if line.startswith("rm "):
                self.assertNotIn("$", line)
                self.assertNotIn("*", line)

    def test_a_packaged_driver_is_left_to_its_package(self):
        self.assertNotIn("packaged/2.0", self.text)

    def test_with_packages_still_here_built_files_are_left_to_them(self):
        led = L.Ledger(packages=["realtek-rtl88xxau-dkms"], dkms=["rtl88xxau/5.6"],
                       files=["/usr/lib/modules/6.18/updates/dkms/88XXau.ko.xz",
                              "/etc/modprobe.d/airdriver-blacklist.conf"],
                       dirs=["/var/lib/dkms/rtl88xxau"])
        text = L.undo_script(led, owned=lambda paths: {"/usr/src/rtl88xxau-5.6"} & set(paths))
        self.assertNotIn("rm -f -- /usr/lib/modules", text)
        self.assertNotIn("rm -rf -- /var/lib/dkms/rtl88xxau", text)
        self.assertNotIn("dkms remove", text)
        self.assertIn("rm -f -- /etc/modprobe.d/airdriver-blacklist.conf", text)
        self.assertIn("echo '  /usr/lib/modules/6.18/updates/dkms/88XXau.ko.xz'", text)
        self.assertEqual(subprocess.run(["sh", "-n"], input=text, capture_output=True, text=True).returncode, 0)

    def test_a_driver_no_package_owns_goes_whole_even_with_packages_here(self):
        led = L.Ledger(packages=["dkms"], dkms=["rtl88x2bu/5.13.1"],
                       dirs=["/usr/src/rtl88x2bu-5.13.1", "/var/lib/dkms/rtl88x2bu"])
        text = L.undo_script(led, owned=lambda paths: set())
        self.assertIn("dkms remove rtl88x2bu/5.13.1 --all", text)
        self.assertIn("rm -rf -- /usr/src/rtl88x2bu-5.13.1", text)
        self.assertIn("rm -rf -- /var/lib/dkms/rtl88x2bu", text)

    def test_a_link_made_by_update_alternatives_is_its_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = os.path.join(tmp, "regulatory.db")
            os.symlink("/etc/alternatives/regulatory.db", link)
            plain = os.path.join(tmp, "plain")
            open(plain, "w").write("x")
            self.assertEqual(L.dpkg_owned([link, plain]), {link})

    def test_it_never_removes_packages_and_says_how_to(self):
        commands = [l for l in self.text.splitlines() if not l.startswith(("echo", "#"))]
        self.assertFalse(any("apt" in l or "dpkg" in l for l in commands))
        self.assertIn("sudo apt-get purge dkms iw", self.text)

    def test_the_setting_it_puts_back_is_the_original(self):
        line = [l for l in self.text.splitlines() if "base64 -d" in l][0]
        self.assertIn(b64("it's original\n"), line)
        self.assertIn("> /etc/modprobe.d/a.conf", line)


class Places(unittest.TestCase):
    def test_roots_themselves_are_never_deletable(self):
        for p in ("/etc/modprobe.d", "/etc/modprobe.d/", "/usr/lib/firmware", "/lib/modules/", "/"):
            self.assertFalse(L.allowed_file(p), p)
        for p in ("/usr/src", "/var/lib/dkms", "/usr/src/", "/var/lib", "/usr/src/a/b"):
            self.assertFalse(L.allowed_dir(p), p)

    def test_json_round_trip(self):
        led = L.difference(BEFORE, AFTER, owned=NOTHING_OWNED)
        again = L.Ledger.from_json(json.loads(json.dumps(led.to_json())))
        self.assertEqual(again.to_json(), led.to_json())


if __name__ == "__main__":
    unittest.main()


class AUdevRuleIsPicturedToo(unittest.TestCase):
    def test_a_new_rule_is_a_file_undo_may_delete(self):
        rule = "/etc/udev/rules.d/60-airdriver-cz-bluetooth-off-0e8d-7961.rules"
        after = pic(packages=dict(BEFORE.packages), dkms=[], modules=list(BEFORE.modules),
                    files=list(BEFORE.files) + [rule], dirs=list(BEFORE.dirs),
                    config=dict(BEFORE.config, **{rule: b64("x\n")}))
        led = L.difference(BEFORE, after, owned=NOTHING_OWNED)
        self.assertEqual(led.files, [rule])
        self.assertEqual(led.config, {})          # new, not changed: deleted, not written back
        self.assertIn("/etc/udev/rules.d", L.CONFIG_DIRS)

    def test_udev_rules_elsewhere_are_not_ours_to_delete(self):
        for p in ("/usr/lib/udev/rules.d/80-drivers.rules", "/etc/udev/rules.d",
                  "/etc/udev/rules.d/", "/etc/udev/rules.d/../hwdb.d/x", "/etc/udev/udev.conf"):
            self.assertFalse(L.allowed_file(p), p)
