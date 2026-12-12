"""Plans on this device, and the guards that refuse to touch the board's own Wi-Fi."""
import os
import unittest

from airdriver.core.chipset_db import ChipsetDB
from airdriver.core.detector import Adapter
from airdriver.core.installer import InstallPlan, Step
from airdriver.core.system import SystemInfo

from airdriver_cz import assess as A, device as D, plans
from airdriver_cz.kmod import Claim

DB = ChipsetDB.load()
INFO = SystemInfo(os="Linux (test)", is_linux=False, distro_id="debian", is_debian_based=True,
                  arch="aarch64", kernel_release="6.18.39+rpt-rpi-v8", headers_installed=True,
                  build_tools=True, secure_boot="off", has_internet=True)


def adapter(uid, chip):
    vid, pid = uid.split(":")
    return Adapter(bus="001", device="004", vid=vid, pid=pid, description=uid,
                   chipset=DB.get(chip) if chip else None)


def board(**kw):
    d = D.demo()
    for k, v in kw.items():
        setattr(d, k, v)
    return d


class OnboardWifiIsOffLimits(unittest.TestCase):
    def test_plan_that_blacklists_brcmfmac_is_refused(self):
        plan = InstallPlan(adapter=None, chipset=None, method="dkms_git", summary="x")
        plan.steps.append(Step(title="blacklist", kind="write", path="/etc/modprobe.d/x.conf",
                               content="blacklist brcmfmac\n", privileged=True))
        g = plans.guard(plan, board())
        self.assertFalse(g.runnable)
        self.assertIn("brcmfmac", g.refusals[0])

    def test_plan_that_unloads_brcmfmac_is_refused(self):
        for shell in ("sudo modprobe -r brcmfmac 2>/dev/null || true",
                      "sudo modprobe -r 'brcmfmac'", "sudo rmmod brcmfmac",
                      "sudo modprobe --remove brcmfmac"):
            plan = InstallPlan(adapter=None, chipset=None, method="x", summary="x")
            plan.steps.append(Step(title="t", shell=shell, privileged=True))
            self.assertTrue(plans.guard(plan, board()).refusals, shell)

    def test_check_kill_is_refused(self):
        plan = InstallPlan(adapter=None, chipset=None, method="x", summary="x")
        plan.steps.append(Step(title="t", shell="sudo airmon-ng check kill"))
        self.assertTrue(any("NetworkManager" in r for r in plans.guard(plan, board()).refusals))

    def test_removing_a_usb_broadcom_dongle_is_refused(self):
        """It shares brcmfmac with the board, so removing it would take the board offline."""
        chip = DB.get("brcmfmac")
        self.assertIsNotNone(chip, "the database should carry a USB Broadcom family")
        g = plans.remove_plan(chip, INFO, board())
        self.assertFalse(g.runnable)

    def test_unrelated_unload_is_allowed(self):
        plan = InstallPlan(adapter=None, chipset=None, method="x", summary="x")
        plan.steps.append(Step(title="t", shell="sudo modprobe -r r8188eu 2>/dev/null || true"))
        self.assertEqual(plans.guard(plan, board()).refusals, [])

    def test_no_onboard_interface_means_nothing_to_protect(self):
        plan = InstallPlan(adapter=None, chipset=None, method="x", summary="x")
        plan.steps.append(Step(title="t", shell="sudo modprobe -r brcmfmac"))
        self.assertEqual(plans.guard(plan, board(onboard=[])).refusals, [])


class LoadBeforeBuild(unittest.TestCase):
    def test_in_kernel_driver_is_loaded_not_built(self):
        ad = adapter("0bda:8812", "rtl8812au")
        a = A.assess(A.AdapterFacts("0bda:8812", "x", chipset=ad.chipset,
                                    claims=[Claim("rtw88_8812au", True, True)]))
        g = plans.install_plan(ad, a, INFO, board())
        self.assertEqual(g.plan.method, "kernel_native")
        self.assertEqual(g.step_timeout, plans.STEP_TIMEOUT)
        self.assertEqual(g.risks, [])
        self.assertTrue(any("rtw88_8812au" in s.title for s in g.plan.steps))

    def test_build_is_explicit_and_long(self):
        ad = adapter("0bda:8812", "rtl8812au")
        a = A.assess(A.AdapterFacts("0bda:8812", "x", chipset=ad.chipset,
                                    claims=[Claim("rtw88_8812au", True, True)]))
        g = plans.install_plan(ad, a, INFO, board(), build=True)
        self.assertNotEqual(g.plan.method, "kernel_native")
        self.assertEqual(g.step_timeout, plans.BUILD_STEP_TIMEOUT)
        self.assertGreater(plans.BUILD_STEP_TIMEOUT, 45 * 60)

    def test_build_risks_are_shown_before_confirming(self):
        ad = adapter("0bda:8812", "rtl8812au")
        a = A.assess(A.AdapterFacts("0bda:8812", "x", chipset=ad.chipset, claims=[]))
        g = plans.install_plan(ad, a, INFO, board(mem_total_mb=384, swap_total_mb=0,
                                                   disk_free_mb=300))
        text = " ".join(g.risks)
        self.assertIn("memory", text)
        self.assertIn("free", text)
        self.assertIn("long compile", text)

    def test_unknown_chip_loads_the_kernels_module(self):
        ad = adapter("aaaa:bbbb", None)
        a = A.assess(A.AdapterFacts("aaaa:bbbb", "x", claims=[Claim("mt7921u", True, True)]))
        g = plans.install_plan(ad, a, INFO, board(), firmware_missing=["mediatek/WIFI_RAM_CODE_MT7961_1.bin"])
        cmds = " ".join(s.shell or "" for s in g.plan.steps)
        self.assertIn("modprobe mt7921u", cmds)
        self.assertIn("firmware-mediatek", cmds)
        self.assertTrue(g.runnable)

    def test_unsupported_has_nothing_to_run(self):
        ad = adapter("1234:abcd", None)
        a = A.assess(A.AdapterFacts("1234:abcd", "x"))
        self.assertFalse(plans.install_plan(ad, a, INFO, board()).runnable)


class Tools(unittest.TestCase):
    def test_installs_only_what_is_missing(self):
        g = plans.tools_plan(board(iw=True, aircrack=False))
        self.assertIn("aircrack-ng", g.plan.steps[-1].shell)
        self.assertNotIn(" iw", g.plan.steps[-1].shell)

    def test_offline_is_refused_with_a_reason(self):
        g = plans.tools_plan(board(internet=False))
        self.assertTrue(any("internet" in r for r in g.refusals))

    def test_nothing_missing_is_not_runnable(self):
        self.assertFalse(plans.tools_plan(board(iw=True, aircrack=True)).runnable)


class FirmwarePackages(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(plans.firmware_package("rtw88/rtw8812a_fw.bin"), "firmware-realtek")
        self.assertEqual(plans.firmware_package("mediatek/WIFI_RAM_CODE_MT7961_1.bin"), "firmware-mediatek")
        self.assertEqual(plans.firmware_package("htc_9271-1.4.0.fw"), "firmware-atheros")
        self.assertEqual(plans.firmware_package("rt2870.bin"), "firmware-misc-nonfree")
        self.assertEqual(plans.firmware_package("unknown/blob.bin"), "")



class TheBoardsOwnRadioIsLeftAlone(unittest.TestCase):
    """The engine's bring-up steps unblock, raise and enable every radio. On
    the device, 2026-12-12, that ran `ip link set wlan0 up` on the board's own
    interface and printed its hardware address in the run log."""

    def every_plan(self):
        for uid, chip in (("0cf3:9271", "ar9271"), ("0bda:8812", "rtl8812au"), ("0e8d:7961", "mt7921au")):
            a = adapter(uid, chip)
            f = A.AdapterFacts(usb_id=uid, title=uid, chipset=a.chipset,
                               claims=[Claim(a.chipset.kernel_native.module, True, True)]
                               if a.chipset.kernel_native else [])
            yield plans.install_plan(a, A.assess(f), INFO, board())
            if any(d.method != "kernel_native" for d in a.chipset.drivers):
                yield plans.install_plan(a, A.assess(f), INFO, board(), build=True)

    def test_no_step_acts_on_every_radio(self):
        seen = 0
        for g in self.every_plan():
            shells = [s.shell for s in g.plan.steps if s.shell]
            seen += len(shells)
            for sh in shells:
                self.assertNotIn("rfkill unblock all", sh)
                self.assertNotIn("nmcli radio", sh)
            self.assertEqual(plans.touches_every_radio(g.plan), [])
        self.assertGreater(seen, 6)

    def test_the_bring_up_steps_skip_the_boards_interface_and_show_no_address(self):
        for g in self.every_plan():
            ups = [s.shell for s in g.plan.steps if s.shell and "ip link set" in s.shell]
            self.assertTrue(ups)
            for sh in ups:
                self.assertIn('case " wlan0 " in', sh)
                self.assertNotIn("ip -brief", sh)      # that line printed the address
                self.assertNotIn("sudo ", sh)

    def test_a_leftover_all_radios_step_is_refused_not_run(self):
        plan = InstallPlan(adapter=None, chipset=None, method="kernel_native", summary="x")
        plan.steps.append(Step(title="radio", shell="nmcli radio all on", privileged=True))
        g = plans.guard(plan, board())
        self.assertFalse(g.runnable)
        self.assertIn("every radio", g.refusals[0])

    def test_the_rewritten_steps_are_valid_shell_and_do_what_they_say(self):
        import shutil, subprocess, tempfile
        if not shutil.which("bash"):
            self.skipTest("no bash")
        plan = InstallPlan(adapter=None, chipset=None, method="kernel_native", summary="x")
        from airdriver.core import installer
        installer._append_bringup(plan)
        plans.spare_onboard(plan, board())
        for s in plan.steps:
            self.assertEqual(subprocess.run(["bash", "-n", "-c", s.shell]).returncode, 0, s.title)
        # With no onboard interface the list is empty and the shell still parses.
        plan2 = InstallPlan(adapter=None, chipset=None, method="kernel_native", summary="x")
        installer._append_bringup(plan2)
        plans.spare_onboard(plan2, board(onboard=[]))
        for s in plan2.steps:
            self.assertEqual(subprocess.run(["bash", "-n", "-c", s.shell]).returncode, 0, s.title)
        # Run the bring-up against a fake /sys: wlan0 is skipped, wlan1 is raised.
        d = tempfile.mkdtemp()
        for i in ("wlan0", "wlan1", "eth0"):
            os.makedirs(os.path.join(d, i, "wireless") if i != "eth0" else os.path.join(d, i))
        up = next(s.shell for s in plan.steps if "ip link set" in s.shell)
        up = up.replace("/sys/class/net", d)
        out = subprocess.run(["bash", "-c", "ip() { echo RAN ip \"$@\"; }; " + up],
                             capture_output=True, text=True).stdout
        self.assertIn("RAN ip link set wlan1 up", out)
        self.assertNotIn("wlan0", out)


if __name__ == "__main__":
    unittest.main()


class CardputerDetection(unittest.TestCase):
    def test_our_own_launcher_entry_does_not_make_a_cardputer(self):
        import tempfile
        from airdriver_cz import device
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "usr/share/APPLaunch/applications"))
            open(os.path.join(root, "usr/share/APPLaunch/applications/airdriver-cz.desktop"), "w").close()
            self.assertFalse(device.is_cardputer_zero(root))
            os.makedirs(os.path.join(root, "usr/share/APPLaunch/bin"))
            self.assertTrue(device.is_cardputer_zero(root))


class Undo(unittest.TestCase):
    """The undo plan removes what the ledger holds and nothing else."""

    def setUp(self):
        from airdriver_cz import ledger as L
        self.L = L
        self.led = L.Ledger(packages=["bc", "dkms", "iw"], dkms=["rtl88x2bu/5.13.1"],
                            modules=["88x2bu", "brcmfmac"],
                            files=["/etc/modprobe.d/airdriver-blacklist.conf"],
                            dirs=["/usr/src/rtl88x2bu-5.13.1"],
                            config={"/etc/modprobe.d/a.conf":
                                    __import__("base64").b64encode(b"options x y=1\n").decode()})

    def shells(self, g):
        return "\n".join(s.shell or "" for s in g.plan.steps)

    def test_nothing_added_is_nothing_to_run(self):
        g = plans.restore_plan(self.L.Ledger(), board())
        self.assertFalse(g.runnable)
        self.assertEqual(g.plan.steps[0].kind, "note")
        self.assertIn("added nothing", g.plan.summary)

    def test_only_an_update_is_nothing_to_run(self):
        g = plans.restore_plan(self.L.Ledger(upgraded=[["libc6", "1", "2"]]), board())
        self.assertFalse(g.runnable)

    def test_it_names_what_it_removes(self):
        g = plans.restore_plan(self.led, board())
        self.assertTrue(g.runnable, g.refusals)
        titles = [s.title for s in g.plan.steps]
        self.assertTrue(any("bc, dkms, iw" in t for t in titles))
        self.assertIn("Remove the built driver rtl88x2bu/5.13.1", titles)
        self.assertIn("Delete /etc/modprobe.d/airdriver-blacklist.conf", titles)
        self.assertIn("Delete /usr/src/rtl88x2bu-5.13.1", titles)
        self.assertIn("3 packages", g.plan.summary)

    def test_order_drivers_then_packages_then_files(self):
        g = plans.restore_plan(self.led, board())
        sh = self.shells(g)
        self.assertLess(sh.index("modprobe -r"), sh.index("dkms remove"))
        self.assertLess(sh.index("dkms remove"), sh.index("apt-get purge"))
        self.assertLess(sh.index("apt-get purge"), sh.index("rm -f --"))
        self.assertLess(sh.index("rm -rf --"), sh.index("depmod -a"))

    def test_the_boards_own_driver_is_never_unloaded(self):
        g = plans.restore_plan(self.led, board())
        self.assertFalse(g.refusals)
        self.assertNotIn("brcmfmac", self.shells(g))
        self.assertIn("modprobe -r 88x2bu", self.shells(g))

    def test_modules_the_boards_driver_stands_on_are_protected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as sysfs:
            for mod, holders in (("brcmfmac", []), ("brcmutil", ["brcmfmac"]),
                                 ("cfg80211", ["brcmfmac", "mac80211"]), ("mac80211", ["mt76"]),
                                 ("rfkill", ["cfg80211"])):
                os.makedirs(os.path.join(sysfs, mod, "holders"))
                for h in holders:
                    os.mkdir(os.path.join(sysfs, mod, "holders", h))
            keep = plans.protected_modules(board(), sysfs)
        self.assertEqual(keep, {"brcmfmac", "brcmutil", "cfg80211", "rfkill"})

    def test_a_changed_setting_is_written_back(self):
        g = plans.restore_plan(self.led, board())
        w = [s for s in g.plan.steps if s.kind == "write"]
        self.assertEqual(len(w), 1)
        self.assertEqual((w[0].path, w[0].content), ("/etc/modprobe.d/a.conf", "options x y=1\n"))

    def test_every_delete_names_one_path_in_full(self):
        g = plans.restore_plan(self.led, board())
        for line in self.shells(g).splitlines():
            if line.startswith("rm "):
                self.assertRegex(line, r"^rm -r?f -- /[A-Za-z0-9._/+-]+$")

    def test_many_files_are_grouped_by_directory(self):
        self.led.files = [f"/usr/lib/modules/6.18/updates/dkms/m{i}.ko.xz" for i in range(9)]
        g = plans.restore_plan(self.led, board())
        titles = [s.title for s in g.plan.steps]
        self.assertIn("Delete 9 files it created in /usr/lib/modules/6.18/updates/dkms", titles)
        self.assertEqual(self.shells(g).count("rm -f -- /usr/lib/modules/"), 9)

    def test_what_is_reviewed_is_what_runs(self):
        a = plans.restore_plan(self.led, board()).digest
        self.assertEqual(a, plans.restore_plan(self.led, board()).digest)
        self.led.packages.append("git")
        self.assertNotEqual(a, plans.restore_plan(self.led, board()).digest)

    def _purge(self, drags):
        """Run the package step against a stand-in apt-get. `drags` maps a
        package to something else its removal would take along."""
        import subprocess
        import tempfile
        g = plans.restore_plan(self.L.Ledger(packages=["bc", "dkms", "iw"]), board())
        shell = [s.shell for s in g.plan.steps if s.shell and "apt-get purge" in s.shell][0]
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "log")
            fake = os.path.join(tmp, "apt-get")
            lines = ["#!/bin/bash", 'if [ "$1" = "-s" ]; then shift; shift',
                     '  for p in "$@"; do echo "Purg $p [1.0]"; case "$p" in']
            for pkg, other in drags.items():
                lines.append(f'    {pkg}) echo "Remv {other} [2.0]";;')
            lines += ["  esac; done; exit 0; fi", f'echo "$@" >> {log}', "exit 0"]
            open(fake, "w").write("\n".join(lines) + "\n")
            os.chmod(fake, 0o755)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])
            p = subprocess.run(["bash", "-c", shell], capture_output=True, text=True, env=env)
            ran = open(log).read().splitlines() if os.path.exists(log) else []
        return p.returncode, p.stdout, ran

    def test_packages_nothing_else_needs_go_in_one_step(self):
        rc, _out, ran = self._purge({})
        self.assertEqual(rc, 0)
        self.assertEqual(ran, ["purge -y bc dkms iw"])

    def test_a_package_something_else_now_needs_is_kept(self):
        rc, out, ran = self._purge({"dkms": "someone-elses-driver"})
        self.assertEqual(rc, 0)
        self.assertEqual(ran, ["purge -y bc", "purge -y iw"])
        self.assertIn("kept dkms: removing it would also remove someone-elses-driver", out)

    def test_taking_another_of_its_own_along_is_fine(self):
        rc, _out, ran = self._purge({"dkms": "bc"})
        self.assertEqual(rc, 0)
        self.assertEqual(ran, ["purge -y bc dkms iw"])


class BluetoothHalfOff(unittest.TestCase):
    """One adapter model's Bluetooth interfaces are left unused; nothing else."""

    def plan(self, **kw):
        base = dict(bt_ifaces=3, already=False, stuck=True)
        base.update(kw)
        return plans.bt_off_plan(adapter("0e8d:7961", None), "0e8d:7961", "MediaTek MT7921AU",
                                 board(), **base)

    def test_it_writes_one_rule_and_reloads(self):
        g = self.plan()
        self.assertTrue(g.runnable, g.refusals)
        self.assertEqual(g.plan.method, "bt_off")
        writes = [s for s in g.plan.steps if s.kind == "write"]
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0].path, "/etc/udev/rules.d/60-airdriver-cz-bluetooth-off-0e8d-7961.rules")
        self.assertTrue(writes[0].privileged)
        cmds = [s.shell for s in g.plan.steps if s.kind == "cmd"]
        self.assertEqual(len(cmds), 1)
        self.assertIn("udevadm control --reload", cmds[0])
        self.assertTrue(cmds[0].startswith("if command -v udevadm"))    # no udev: nothing to tell

    def test_the_rule_names_only_this_adapters_bluetooth_interfaces(self):
        rule = [ln for ln in plans.bt_rule("0e8d:7961", "MediaTek MT7921AU").splitlines()
                if ln and not ln.startswith("#")]
        self.assertEqual(len(rule), 1)
        r = rule[0]
        for part in ('ATTRS{idVendor}=="0e8d"', 'ATTRS{idProduct}=="7961"',
                     'ATTR{bInterfaceClass}=="e0"', 'ATTR{bInterfaceSubClass}=="01"',
                     'ATTR{bInterfaceProtocol}=="01"', 'ENV{DEVTYPE}=="usb_interface"',
                     'ATTR{authorized}="0"'):
            self.assertIn(part, r)
        self.assertNotIn("ff", r)                 # never the vendor-class (Wi-Fi) interface
        self.assertNotIn("blacklist", plans.bt_rule("0e8d:7961"))   # btusb stays for other devices

    def test_the_rule_sorts_before_the_one_that_loads_drivers(self):
        name = os.path.basename(plans.bt_rule_path("0E8D:7961"))
        self.assertLess(name, "80-drivers.rules")
        self.assertEqual(name, name.lower())

    def test_a_title_cannot_write_a_second_rule(self):
        text = plans.bt_rule("0e8d:7961", 'x"\nACTION=="add", RUN+="/bin/sh"\n$(id) `id`')
        lines = [ln for ln in text.splitlines() if ln and not ln.startswith("#")]
        self.assertEqual(len(lines), 1)
        self.assertNotIn("RUN", lines[0])
        for bad in ('"', "$", "`", "="):
            self.assertNotIn(bad, text.splitlines()[0])

    def test_only_a_vid_pid_makes_a_rule(self):
        for bad in ("", "0e8d", "0e8d:7961:1", "0e8d:79 1", '0e8d:79"1', "../x:7961"):
            with self.assertRaises(ValueError):
                plans.bt_rule(bad)

    def test_stuck_asks_for_a_restart_and_not_stuck_for_a_replug(self):
        self.assertTrue(self.plan(stuck=True).plan.needs_reboot)
        g = self.plan(stuck=False)
        self.assertFalse(g.plan.needs_reboot)
        self.assertTrue(any("plugged in" in w for w in g.plan.warnings))

    def test_with_the_bluetooth_driver_already_loaded_a_replug_is_not_enough(self):
        g = self.plan(stuck=False, driver_loaded=True)
        self.assertTrue(g.plan.needs_reboot)
        self.assertTrue(any("restarts" in w for w in g.plan.warnings))
        self.assertFalse(any("plug it back in" in w for w in g.plan.warnings))

    def test_nothing_to_do_is_not_runnable(self):
        self.assertFalse(self.plan(bt_ifaces=0).runnable)
        self.assertFalse(self.plan(already=True).runnable)

    def test_undo_removes_the_rule_and_tells_udev(self):
        from airdriver_cz import ledger as L
        path = plans.bt_rule_path("0e8d:7961")
        self.assertTrue(L.allowed_file(path))
        g = plans.restore_plan(L.Ledger(files=[path]), board())
        self.assertTrue(g.runnable, g.refusals)
        self.assertIn(f"Delete {path}", [s.title for s in g.plan.steps])
        self.assertTrue(any("udevadm control --reload" in (s.shell or "") for s in g.plan.steps))
        text = L.undo_script(L.Ledger(files=[path]), owned=lambda paths: set())
        self.assertIn(f"rm -f -- {path}", text)
        self.assertIn("udevadm control --reload", text)

    def test_undo_without_a_rule_does_not_touch_udev(self):
        from airdriver_cz import ledger as L
        g = plans.restore_plan(L.Ledger(files=["/etc/modprobe.d/airdriver-blacklist.conf"]), board())
        self.assertFalse(any("udevadm" in (s.shell or "") for s in g.plan.steps))


class Restart(unittest.TestCase):
    def test_it_is_one_reviewed_step_and_nothing_else(self):
        g = plans.restart_plan(board())
        self.assertTrue(g.runnable, g.refusals)
        self.assertEqual(g.plan.method, "restart")
        self.assertEqual([s.shell for s in g.plan.steps], ["systemctl reboot"])
        self.assertTrue(g.plan.steps[0].privileged)
        self.assertFalse(g.plan.steps[0].optional)
        self.assertFalse(g.plan.needs_reboot)       # it is the restart; it does not ask for one
        self.assertEqual(len(g.digest), 16)
