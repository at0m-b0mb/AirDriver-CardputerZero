"""The verdict matrix and the readiness chain."""
import unittest

from airdriver.core.chipset_db import ChipsetDB

from airdriver_cz import assess as A
from airdriver_cz.kmod import Claim, Firmware
from airdriver_cz.proofs import Proof

DB = ChipsetDB.load()


def facts(uid, chip=None, **kw):
    return A.AdapterFacts(usb_id=uid, title=uid, chipset=DB.get(chip) if chip else None,
                          kernel="6.18.39+rpt-rpi-v8", **kw)


def stage(a, key):
    return next(s for s in a.stages if s.key == key)


class Verdicts(unittest.TestCase):
    def test_bound_interface_is_working(self):
        a = A.assess(facts("0bda:8812", "rtl8812au", iface_name="wlan1",
                           iface_driver="rtw88_8812au",
                           claims=[Claim("rtw88_8812au", True, True)]))
        self.assertEqual(a.verdict, "working")
        self.assertEqual(stage(a, "iface").state, A.PROVEN)
        self.assertEqual(stage(a, "driver").state, A.PROVEN)

    def test_kernel_claim_means_load_not_build(self):
        a = A.assess(facts("0cf3:9271", "ar9271", claims=[Claim("ath9k_htc", True, True)]))
        self.assertEqual(a.verdict, "load")
        self.assertEqual(a.driver, "ath9k_htc")
        self.assertTrue(a.can_install)
        self.assertFalse(a.can_build)

    def test_injection_grade_chip_offers_the_build(self):
        """RTL8812AU loads in-kernel, but its injection record is the out-of-tree driver."""
        a = A.assess(facts("0bda:8812", "rtl8812au", claims=[Claim("rtw88_8812au", True, True)]))
        self.assertEqual(a.verdict, "load")
        self.assertTrue(a.can_build)
        self.assertTrue(any("out-of-tree" in c for c in a.cautions))

    def test_out_of_tree_driver_already_bound_offers_nothing_more(self):
        a = A.assess(facts("0bda:8812", "rtl8812au", iface_name="wlan1",
                           iface_driver="rtl88XXau", claims=[Claim("rtw88_8812au", True, True)]))
        self.assertEqual(a.verdict, "working")
        self.assertFalse(a.can_build)
        self.assertFalse(any("injection record" in c for c in a.cautions))

    def test_known_chip_without_kernel_driver_needs_a_build(self):
        a = A.assess(facts("0bda:8812", "rtl8812au", claims=[]))  # e.g. a kernel without rtw88
        self.assertEqual(a.verdict, "build")
        self.assertTrue(a.can_install and a.can_build)
        self.assertEqual(stage(a, "driver").state, A.PENDING)

    def test_missing_firmware_is_its_own_verdict(self):
        a = A.assess(facts("0cf3:9271", "ar9271", claims=[Claim("ath9k_htc", True, True)],
                           firmware=Firmware(["htc_9271-1.4.0.fw"], [])))
        self.assertEqual(a.verdict, "firmware")
        self.assertTrue(any("htc_9271" in c for c in a.cautions))

    def test_partial_firmware_is_not_missing(self):
        """Modules list firmware for several chip variants; one present is normal."""
        a = A.assess(facts("0cf3:9271", "ar9271", claims=[Claim("ath9k_htc", True, True)],
                           firmware=Firmware(["htc_9271-1.4.0.fw", "htc_7010-1.4.0.fw"],
                                             ["htc_9271-1.4.0.fw"])))
        self.assertEqual(a.verdict, "load")

    def test_contested_id_is_never_guessed(self):
        a = A.assess(facts("148f:760a", contested={"drivers": ["mt7601u", "mt76x0u"]},
                           claims=[Claim("mt7601u", True, True), Claim("mt76x0u", True, True)]))
        self.assertEqual(a.verdict, "contested")
        self.assertFalse(a.can_install)

    def test_unknown_but_kernel_claimed_still_loads(self):
        a = A.assess(facts("aaaa:bbbb", claims=[Claim("mt7921u", True, True)]))
        self.assertEqual(a.verdict, "load")
        self.assertEqual(stage(a, "known").state, A.CLAIMED)
        self.assertEqual(stage(a, "monitor").state, A.UNKNOWN)

    def test_nothing_anywhere_is_unsupported(self):
        a = A.assess(facts("1234:abcd"))
        self.assertEqual(a.verdict, "unsupported")
        self.assertFalse(a.can_install)
        self.assertIn("contribute", a.detail)

    def test_kernel_driver_prefers_the_one_airdriver_names(self):
        f = facts("0bda:8812", "rtl8812au",
                  claims=[Claim("aaa_other", True, True), Claim("rtw88_8812au", True, True)])
        self.assertEqual(A.kernel_driver(f), "rtw88_8812au")


class ClaimsAreNotProofs(unittest.TestCase):
    def test_database_claim_is_hollow(self):
        a = A.assess(facts("0cf3:9271", "ar9271", iface_name="wlan1", iface_driver="ath9k_htc"))
        self.assertEqual(stage(a, "monitor").state, A.CLAIMED)
        self.assertEqual(stage(a, "inject").state, A.CLAIMED)

    def test_proof_with_the_bound_driver_is_filled(self):
        p = Proof(driver="ath9k_htc", monitor=True, injection="working", at="2026-12-03T10:00:00")
        a = A.assess(facts("0cf3:9271", "ar9271", iface_name="wlan1", iface_driver="ath9k_htc", proof=p))
        self.assertEqual(stage(a, "monitor").state, A.PROVEN)
        self.assertEqual(stage(a, "inject").state, A.PROVEN)
        self.assertIn("2026-12-03", stage(a, "inject").detail)

    def test_proof_with_another_driver_does_not_count(self):
        """Proven with rtw88, then the out-of-tree driver was installed: unproven again."""
        p = Proof(driver="rtw88_8812au", monitor=True, injection="working", at="2026-12-03")
        a = A.assess(facts("0bda:8812", "rtl8812au", iface_name="wlan1", iface_driver="rtl88XXau", proof=p))
        self.assertEqual(stage(a, "monitor").state, A.CLAIMED)

    def test_no_ap_is_not_a_failure(self):
        p = Proof(driver="ath9k_htc", monitor=True, injection="no_ap", at="2026-12-03")
        a = A.assess(facts("0cf3:9271", "ar9271", iface_name="wlan1", iface_driver="ath9k_htc", proof=p))
        self.assertEqual(stage(a, "inject").state, A.CLAIMED)
        self.assertIn("no AP", stage(a, "inject").detail)

    def test_failed_monitor_is_shown_as_failed(self):
        p = Proof(driver="ath9k_htc", monitor=False, at="2026-12-03")
        a = A.assess(facts("0cf3:9271", "ar9271", iface_name="wlan1", iface_driver="ath9k_htc", proof=p))
        self.assertEqual(stage(a, "monitor").state, A.NO)

    def test_chip_that_cannot_is_no_not_unknown(self):
        chip = next(c for c in DB.all() if not c.monitor_mode)
        a = A.assess(facts("ffff:0001", chip.id))
        self.assertEqual(stage(a, "monitor").state, A.NO)


class Cautions(unittest.TestCase):
    def test_high_draw_adapter_is_flagged(self):
        a = A.assess(facts("0bda:8813", "rtl8814au", claims=[Claim("rtw88_8814au", True, True)]))
        self.assertTrue(any("powered hub" in c for c in a.cautions))

    def test_reference_table_is_disclosed(self):
        a = A.assess(facts("0cf3:9271", "ar9271", claims=[Claim("ath9k_htc", True, True)],
                           kernel_source="reference"))
        self.assertTrue(any("not from this system" in c for c in a.cautions))

    def test_six_stages_in_order(self):
        a = A.assess(facts("1234:abcd"))
        self.assertEqual([s.key for s in a.stages],
                         ["seen", "known", "driver", "iface", "monitor", "inject"])



class TheKernelAlreadyTried(unittest.TestCase):
    """udev loads the driver at plug-in, so by the time anyone looks, "the
    driver is in the kernel" may mean "it is loaded and could not start this
    adapter". Seen on the device 2026-12-12 with an MT7921AU: install was
    offered, ran, changed nothing, and the result said Done."""

    CLAIMS = [Claim("mt7921u", True, True)]

    def test_loaded_but_not_bound_is_failing_and_install_is_not_offered(self):
        a = A.assess(facts("0e8d:7961", "mt7921au", claims=self.CLAIMS,
                           module_loaded=True, driver_bound=False, probe_error=-110))
        self.assertEqual(a.verdict, "failing")
        self.assertFalse(a.can_install)
        self.assertIn("already", a.detail)
        self.assertIn("-110", a.detail)
        self.assertIn("change nothing", a.detail)
        self.assertEqual(stage(a, "driver").state, A.NO)
        self.assertTrue(any("powered" in c for c in a.cautions))

    def test_failing_without_a_readable_log_still_says_so(self):
        a = A.assess(facts("0e8d:7961", "mt7921au", claims=self.CLAIMS, module_loaded=True))
        self.assertEqual(a.verdict, "failing")
        self.assertIn("did not start", a.detail)

    def test_a_missing_file_is_not_blamed_on_power(self):
        a = A.assess(facts("0e8d:7961", "mt7921au", claims=self.CLAIMS,
                           module_loaded=True, probe_error=-2))
        self.assertEqual(a.verdict, "failing")
        self.assertFalse(any("powered" in c for c in a.cautions))

    def test_bound_with_no_interface_is_starting(self):
        a = A.assess(facts("0e8d:7961", "mt7921au", claims=self.CLAIMS,
                           module_loaded=True, driver_bound=True))
        self.assertEqual(a.verdict, "starting")
        self.assertFalse(a.can_install)

    def test_module_not_loaded_is_still_load(self):
        a = A.assess(facts("0e8d:7961", "mt7921au", claims=self.CLAIMS))
        self.assertEqual(a.verdict, "load")
        self.assertTrue(a.can_install)

    def test_an_interface_wins_over_everything(self):
        a = A.assess(facts("0e8d:7961", "mt7921au", claims=self.CLAIMS, iface_name="wlan1",
                           iface_driver="mt7921u", module_loaded=True, driver_bound=True))
        self.assertEqual(a.verdict, "working")

    def test_missing_firmware_is_named_before_failing(self):
        a = A.assess(facts("0cf3:9271", "ar9271", claims=[Claim("ath9k_htc", True, True)],
                           firmware=Firmware(["htc_9271-1.4.0.fw"], []), module_loaded=True))
        self.assertEqual(a.verdict, "firmware")


if __name__ == "__main__":
    unittest.main()


class StillTryingAndGettingNowhere(unittest.TestCase):
    def _bound(self, **kw):
        return A.assess(facts("0e8d:7961", "mt7921au", claims=[Claim("mt7921u", True, True)],
                              module_loaded=True, driver_bound=True, **kw))

    def test_a_bound_driver_that_keeps_failing_is_not_starting(self):
        a = self._bound(stalled=14, probe_error=-110)
        self.assertEqual(a.verdict, "failing")
        self.assertIn("not answering", a.detail)
        self.assertIn("-110", a.detail)
        self.assertFalse(a.can_install)
        self.assertTrue(any("hub" in c.lower() or "power" in c.lower() for c in a.cautions), a.cautions)

    def test_a_quiet_bound_driver_is_starting(self):
        self.assertEqual(self._bound().verdict, "starting")
        self.assertEqual(self._bound(stalled=2, probe_error=-110).verdict, "starting")
