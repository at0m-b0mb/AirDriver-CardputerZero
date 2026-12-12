"""The kernel table: modules.alias parsing, matching, firmware."""
import os
import tempfile
import unittest

from airdriver_cz import kmod

ALIAS = """\
# Aliases extracted from modules themselves.
alias usb:v0BDAp8812d*dc*dsc*dp*icFFiscFFipFFin* rtw88_8812au
alias usb:v2357p0120d*dc*dsc*dp*icFFiscFFipFFin* rtw88_8821au
alias usb:v0CF3p9271d*dc*dsc*dp*ic*isc*ip*in* ath9k_htc
alias usb:v148Fp*d*dc*dsc*dp*icFFiscFFipFFin* rt2800usb
alias usb:v*p*d*dc*dsc*dp*ic08isc06ip50in* usb_storage
alias usb:v0BDAp8812d*dc*dsc*dp*ic08isc*ip*in* not_wifi_mod
alias pci:v000010ECd0000C822sv*sd*bc*sc*i* rtw88_8822ce
alias usb:v0BDAp8812d*dc*dsc*dp*icFFiscFFipFFin* ../../evil
"""

DEP = """\
kernel/drivers/net/wireless/realtek/rtw88/rtw88_8812au.ko.xz: kernel/drivers/net/wireless/realtek/rtw88/rtw88_usb.ko.xz
kernel/drivers/net/wireless/realtek/rtw88/rtw88_8821au.ko.xz:
kernel/drivers/net/wireless/ath/ath9k/ath9k_htc.ko.xz:
kernel/drivers/net/wireless/ralink/rt2x00/rt2800usb.ko.xz:
kernel/drivers/net/wireless/realtek/rtw88/rtw88_8822ce.ko.xz:
kernel/drivers/usb/storage/usb-storage.ko.xz:
kernel/drivers/misc/not_wifi_mod.ko.xz:
"""


class AliasTable(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        k = os.path.join(self.tmp.name, "6.18.39+rpt-rpi-v8")
        os.makedirs(k)
        open(os.path.join(k, "modules.alias"), "w").write(ALIAS)
        open(os.path.join(k, "modules.dep"), "w").write(DEP)
        self.t = kmod.load("6.18.39+rpt-rpi-v8", modules_root=self.tmp.name)

    def test_reads_the_running_kernels_table(self):
        self.assertEqual(self.t.source, "modules.alias")

    def test_exact_claim(self):
        c = self.t.claims_for_id("0bda:8812")
        self.assertEqual(c[0].module, "rtw88_8812au")
        self.assertTrue(c[0].exact and c[0].wireless)

    def test_non_wireless_claim_ranks_after_wireless(self):
        mods = [c.module for c in self.t.claims_for_id("0bda:8812")]
        self.assertEqual(mods, ["rtw88_8812au", "not_wifi_mod"])

    def test_vendor_wide_alias_is_not_exact(self):
        c = self.t.claims_for_id("148f:5370")
        self.assertEqual([x.module for x in c], ["rt2800usb"])
        self.assertFalse(c[0].exact)

    def test_class_wide_alias_says_nothing_about_a_device(self):
        """usb-storage claims every mass-storage interface; that is not a Wi-Fi driver."""
        self.assertEqual(self.t.claims_for_id("1234:abcd"), [])

    def test_pci_ids_match(self):
        self.assertEqual([c.module for c in self.t.claims_for_id("10ec:c822")], ["rtw88_8822ce"])

    def test_malformed_ids_match_nothing(self):
        for bad in ("", "0bda", "0bda:88123", "zzzz:8812", "0bda-8812"):
            self.assertEqual(self.t.claims_for_id(bad), [], bad)

    def test_a_module_name_that_is_a_path_is_dropped(self):
        mods = {c.module for c in self.t.claims_for_id("0bda:8812")}
        self.assertNotIn("../../evil", mods)

    def test_modalias_matching_is_what_modprobe_does(self):
        live = "usb:v0BDAp8812d0000dc00dsc00dp00icFFiscFFipFFin00"
        self.assertEqual([c.module for c in self.t.claims_for_modalias([live])], ["rtw88_8812au"])
        storage = "usb:v0BDAp8812d0000dc00dsc00dp00ic08isc06ip50in00"
        self.assertEqual([c.module for c in self.t.claims_for_modalias([storage])], ["not_wifi_mod"])

    def test_missing_table_falls_back_to_the_reference(self):
        t = kmod.load("9.9.9-nope", modules_root=self.tmp.name)
        self.assertEqual(t.source, "reference")


class Reference(unittest.TestCase):
    """The table generated from the image's pinned kernel package."""

    @classmethod
    def setUpClass(cls):
        cls.t = kmod.load_reference()

    def test_kernel_is_the_pinned_one(self):
        self.assertEqual(self.t.kernel, kmod.REFERENCE_KERNEL)

    def test_known_drivers_of_that_kernel(self):
        expect = {"0bda:8812": "rtw88_8812au", "0bda:8813": "rtw88_8814au",
                  "0cf3:9271": "ath9k_htc", "0e8d:7961": "mt7921u",
                  "148f:3070": "rt2800usb", "0bda:8187": "rtl8187"}
        for uid, mod in expect.items():
            self.assertIn(mod, [c.module for c in self.t.claims_for_id(uid)], uid)

    def test_the_board_sdio_chip_is_not_a_usb_claim(self):
        self.assertEqual(self.t.claims_for_id("02d0:a9a6"), [])


class Firmware(unittest.TestCase):
    def test_present_with_compression_suffix(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "rtw88"))
            open(os.path.join(root, "rtw88", "rtw8812a_fw.bin.xz"), "w").close()
            self.assertTrue(kmod.firmware_present("rtw88/rtw8812a_fw.bin", [root]))
            self.assertFalse(kmod.firmware_present("rtw88/other.bin", [root]))

    def test_traversal_is_never_present(self):
        self.assertFalse(kmod.firmware_present("../../etc/passwd", ["/lib/firmware"]))

    def test_state(self):
        self.assertEqual(kmod.Firmware([], []).state, "none")
        self.assertEqual(kmod.Firmware(["a"], ["a"]).state, "ok")
        self.assertEqual(kmod.Firmware(["a", "b"], ["a"]).state, "partial")
        self.assertEqual(kmod.Firmware(["a"], []).state, "missing")
        self.assertEqual(kmod.Firmware(["a", "b"], ["a"]).missing, ["b"])



class WhatTheKernelDidWithIt(unittest.TestCase):
    # The device's own lines, 2026-12-12.
    LOG = """\
[  726.778019] mt7921u 1-1.3:1.3: probe with driver mt7921u failed with error -110
[ 1332.340673] usb 1-1.3: USB disconnect, device number 10
[ 1353.487617] Bluetooth: hci1: Failed to write uhw reg(-71)
[ 1353.494167] mt7921u 1-1.2:1.3: probe with driver mt7921u failed with error -71
[ 1400.000000] rtw88_8812au: probe of 1-1.4:1.0 failed with error -22
"""

    def test_the_last_error_for_this_device_and_this_driver(self):
        self.assertEqual(kmod.probe_error("/sys/devices/x/1-1.3", "mt7921u", self.LOG), -110)
        self.assertEqual(kmod.probe_error("/sys/devices/x/1-1.2", "mt7921u", self.LOG), -71)

    def test_the_older_wording_is_read_too(self):
        self.assertEqual(kmod.probe_error("/sys/devices/x/1-1.4", "rtw88_8812au", self.LOG), -22)

    def test_another_port_or_another_driver_is_not_this_one(self):
        self.assertIsNone(kmod.probe_error("/sys/devices/x/1-1", "mt7921u", self.LOG))
        self.assertIsNone(kmod.probe_error("/sys/devices/x/1-1.3", "btusb", self.LOG))
        self.assertIsNone(kmod.probe_error("/sys/devices/x/1-1.31", "mt7921u", self.LOG))
        self.assertIsNone(kmod.probe_error("", "mt7921u", self.LOG))
        self.assertIsNone(kmod.probe_error("/sys/devices/x/1-1.3", "bad name; rm", self.LOG))

    def test_bound_drivers_reads_the_interfaces(self):
        d = tempfile.mkdtemp()
        dev = os.path.join(d, "1-1.3")
        os.makedirs(os.path.join(dev, "1-1.3:1.0"))
        os.makedirs(os.path.join(dev, "1-1.3:1.3"))
        os.makedirs(os.path.join(d, "drivers", "btusb"))
        os.makedirs(os.path.join(d, "drivers", "mt7921u"))
        self.assertEqual(kmod.bound_drivers(dev), set())
        os.symlink(os.path.join(d, "drivers", "btusb"), os.path.join(dev, "1-1.3:1.0", "driver"))
        self.assertEqual(kmod.bound_drivers(dev), {"btusb"})
        os.symlink(os.path.join(d, "drivers", "mt7921u"), os.path.join(dev, "1-1.3:1.3", "driver"))
        self.assertEqual(kmod.bound_drivers(dev), {"btusb", "mt7921u"})
        self.assertEqual(kmod.bound_drivers(""), set())
        self.assertEqual(kmod.bound_drivers(os.path.join(d, "gone")), set())

    def test_module_loaded_reads_sys_module(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "module", "rtw88_8812au"))
        self.assertTrue(kmod.module_loaded("rtw88-8812au", d))     # dashes and underscores are one name
        self.assertFalse(kmod.module_loaded("mt7921u", d))
        self.assertFalse(kmod.module_loaded("../module", d))


if __name__ == "__main__":
    unittest.main()


class ALookIsQuick(unittest.TestCase):
    """Matching one adapter against a whole kernel's table must not compile a
    pattern per alias: that took 14 s per look on the device."""

    def setUp(self):
        from airdriver_cz import kmod
        self.kmod = kmod
        lines = [f"alias usb:v{v:04X}p{p:04X}d*dc*dsc*dp*ic*isc*ip*in* other_{v:x}"
                 for v in range(0x1000, 0x1040) for p in range(0x2000, 0x2090)]   # 9216 plain ids
        lines += ["alias usb:v0E8Dp7961d*dc*dsc*dp*ic*isc*ip*in* mt7921u",
                  "alias usb:v0E8Dp*d*dc*dsc*dp*icFFiscFFipFFin* mt_family",
                  "alias usb:v*p*d*dc*dsc*dp*ic08isc06ip50in* usb_storage",
                  "alias usb:v0E8Dp7961d*dc*dsc*dp*icE0isc01ip01in* btusb"]
        self.table = kmod.KernelTable(kernel="test", source="modules.alias")
        kmod._parse_alias_lines(lines, self.table)
        self.alias = ["usb:v0E8Dp7961d0100dcEFdsc02dp01icFFiscFFipFFin03",
                      "usb:v0E8Dp7961d0100dcEFdsc02dp01icE0isc01ip01in00"]

    def test_the_right_modules_claim_it(self):
        mods = {c.module: c.exact for c in self.table.claims_for_modalias(self.alias)}
        # mt_family names the vendor and any product: a claim, not an exact one
        self.assertEqual(mods, {"mt7921u": True, "btusb": True, "mt_family": False})

    def test_it_matches_a_handful_of_patterns_not_thousands(self):
        import fnmatch
        calls = []
        real = fnmatch.fnmatchcase
        fnmatch.fnmatchcase = lambda a, b: calls.append(b) or real(a, b)
        try:
            self.table.claims_for_modalias(self.alias)
            self.table.claims_for_id("0e8d:7961")
        finally:
            fnmatch.fnmatchcase = real
        self.assertLess(len(calls), 40, len(calls))

    def test_by_id_gives_the_same_answer_as_before(self):
        mods = {c.module for c in self.table.claims_for_id("0e8d:7961")}
        self.assertEqual(mods, {"mt7921u", "btusb", "mt_family"})
        self.assertEqual(self.table.claims_for_id("1000:2000")[0].module, "other_1000")
        self.assertEqual(self.table.claims_for_id("ffff:ffff"), [])


class ADriverThatKeepsAsking(unittest.TestCase):
    """Bound, no interface: firmware upload, or a chip that does not answer?"""

    LOG = "\n".join(
        [f"[ {7000 + 3.2 * i:.6f}] mt7921u 1-1.3:1.3: vendor request req:66 off:{6048 + 4 * i:04x} failed:-110"
         for i in range(40)]
        + ["[ 7100.000000] r8152 1-1.1:1.0 eth0: carrier on",
           "[ 7101.000000] mt7921u 1-1.4:1.3: vendor request req:66 off:0018 failed:-110",
           "[ 7102.000000] btusb 1-1.3:1.0: something failed: -22"])

    def test_recent_failures_of_this_driver_on_this_device_are_counted(self):
        from airdriver_cz import kmod
        n, err = kmod.probe_trouble("/sys/devices/x/1-1.3", "mt7921u", log=self.LOG, now=7128.0)
        self.assertEqual(err, -110)
        self.assertEqual(n, 14)          # those from 7083 s on; one every 3.2 s

    def test_old_failures_do_not_count(self):
        from airdriver_cz import kmod
        self.assertEqual(kmod.probe_trouble("/sys/devices/x/1-1.3", "mt7921u", log=self.LOG, now=9000.0),
                         (0, None))

    def test_another_device_or_driver_does_not_count(self):
        from airdriver_cz import kmod
        self.assertEqual(kmod.probe_trouble("/sys/devices/x/1-1.4", "mt7921u", log=self.LOG, now=7102.0),
                         (1, -110))
        self.assertEqual(kmod.probe_trouble("/sys/devices/x/1-1.3", "mt76x2u", log=self.LOG, now=7102.0),
                         (0, None))

    def test_without_a_clock_the_logs_last_line_is_now(self):
        from airdriver_cz import kmod
        real = kmod._uptime
        kmod._uptime = lambda: None
        try:
            n, _ = kmod.probe_trouble("/sys/devices/x/1-1.3", "mt7921u", log=self.LOG)
        finally:
            kmod._uptime = real
        self.assertGreaterEqual(n, 10)


class TheUsbControllerItself(unittest.TestCase):
    """The board's USB host controller logs one line when it can no longer
    stop a request; after that it may not notice plug changes at all."""

    LOG = "\n".join([
        "[  147.201332] usb 1-1.3: reset high-speed USB device number 4 using dwc2",
        "[  149.812215] dwc2 3f980000.usb: dwc2_hc_halt() Channel can't be halted",
        "[  149.812301] Bluetooth: hci0: Opcode 0x0c03 failed: -110",
        "[  155.660114] dwc2 3f980000.usb: dwc2_hc_halt() Channel can't be halted",
        "[  160.000000] mt7921u 1-1.3:1.3: a channel can be halted, says a driver that is not dwc2",
    ])

    def test_each_fault_line_is_counted(self):
        from airdriver_cz import kmod
        self.assertEqual(kmod.host_faults(self.LOG), 2)

    def test_a_quiet_log_or_no_log_is_no_fault(self):
        from airdriver_cz import kmod
        self.assertEqual(kmod.host_faults("[    1.0] usb 1-1: new high-speed USB device"), 0)
        self.assertEqual(kmod.host_faults(None), 0)
        self.assertEqual(kmod.host_faults(""), 0)


class TheOtherHalfOfAComboAdapter(unittest.TestCase):
    def tree(self, aliases):
        import tempfile
        root = tempfile.mkdtemp()
        dev = os.path.join(root, "1-1.3")
        for i, alias in enumerate(aliases):
            d = os.path.join(dev, f"1-1.3:1.{i}")
            os.makedirs(d)
            with open(os.path.join(d, "modalias"), "w") as fh:
                fh.write(alias + "\n")
        os.makedirs(dev, exist_ok=True)
        return dev

    def test_bluetooth_interfaces_are_counted_by_class(self):
        from airdriver_cz import kmod
        dev = self.tree(["usb:v0E8Dp7961d0100dcEFdsc02dp01icE0isc01ip01in00",
                         "usb:v0E8Dp7961d0100dcEFdsc02dp01icE0isc01ip01in01",
                         "usb:v0E8Dp7961d0100dcEFdsc02dp01icE0isc01ip01in02",
                         "usb:v0E8Dp7961d0100dcEFdsc02dp01icFFiscFFipFFin03"])
        self.assertEqual(kmod.bluetooth_interfaces(dev), 3)

    def test_a_plain_wifi_adapter_has_none(self):
        from airdriver_cz import kmod
        dev = self.tree(["usb:v0CF3p9271d0108dcFFdscFFdpFFicFFisc00ip00in00"])
        self.assertEqual(kmod.bluetooth_interfaces(dev), 0)
        self.assertEqual(kmod.bluetooth_interfaces(""), 0)
        self.assertEqual(kmod.bluetooth_interfaces("/nowhere/1-1.9"), 0)
