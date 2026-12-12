"""Whether the USB-A port is connected: the reading behind the switch page."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from airdriver_cz import device as D  # noqa: E402


def bus(*names):
    d = tempfile.mkdtemp()
    for n in names:
        os.mkdir(os.path.join(d, n))
    return d


class UsbAPort(unittest.TestCase):
    def test_a_bus_with_only_its_root_hub_means_the_port_is_off(self):
        # What the device showed with USB-SW on USB (2026-12-12).
        self.assertIs(D.usb_a_on(bus("usb1", "1-0:1.0")), False)

    def test_the_internal_hub_on_the_bus_means_the_port_is_on(self):
        # USB-SW on HUB, nothing plugged in: the hub and the Ethernet chip.
        self.assertIs(D.usb_a_on(bus("usb1", "1-0:1.0", "1-1", "1-1:1.0", "1-1.1", "1-1.1:1.0")), True)

    def test_interfaces_and_root_hubs_alone_do_not_count_as_devices(self):
        self.assertIs(D.usb_a_on(bus("usb1", "usb2", "1-0:1.0", "2-0:1.0")), False)

    def test_no_usb_bus_at_all_is_unknown_not_off(self):
        self.assertIsNone(D.usb_a_on(os.path.join(tempfile.mkdtemp(), "missing")))

    def test_only_a_cardputer_zero_gets_a_reading(self):
        # On any other Linux box an empty bus is not a switch to slide.
        d = D.Device()
        self.assertIsNone(d.usb_a_on)
        self.assertIn("usb_a_on", d.to_json())

    def test_the_simulator_can_show_the_port_off(self):
        old = os.environ.get(D.DEMO_PORT_ENV)
        try:
            os.environ[D.DEMO_PORT_ENV] = "off"
            self.assertIs(D.demo().usb_a_on, False)
            os.environ[D.DEMO_PORT_ENV] = "empty"
            self.assertIs(D.demo().usb_a_on, True)
            del os.environ[D.DEMO_PORT_ENV]
            self.assertIs(D.demo().usb_a_on, True)
        finally:
            if old is not None:
                os.environ[D.DEMO_PORT_ENV] = old


if __name__ == "__main__":
    unittest.main()
