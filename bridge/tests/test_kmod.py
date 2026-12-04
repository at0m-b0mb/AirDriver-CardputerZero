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


if __name__ == "__main__":
    unittest.main()
