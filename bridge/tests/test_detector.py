"""Looking at the USB bus must never wait on a device.

On the Cardputer Zero an adapter whose driver kept retrying it held the
device's lock for minutes. lsusb, and a read of the device's string
attributes, waited with it, and so did every look at the bus: the panel sat on
"Looking for a Wi-Fi adapter" with the adapter plugged in.
"""
import os
import tempfile
import time
import unittest

from airdriver.core import detector
from airdriver.core.chipset_db import ChipsetDB

DB = ChipsetDB.load()

USB_IDS = """\
# a comment
0bda  Realtek Semiconductor Corp.
\t8812  RTL8812AU 802.11a/b/g/n/ac 2T2R DB WLAN Adapter
0e8d  MediaTek Inc.
\t7612  MT7612U 802.11a/b/g/n/ac Wireless Adapter
\t7961  Wireless_Device
\t\t01  an interface line
0fe6  ICS Advent
\t9900  USB 10/100 LAN

C 00  (Defined at Interface level)
"""


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


class NamesFromTheDatabase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.ids = os.path.join(self.dir.name, "usb.ids")
        _write(self.ids, USB_IDS)

    def tearDown(self):
        self.dir.cleanup()

    def test_vendor_and_product(self):
        self.assertEqual(detector._usb_ids_name("0e8d", "7961", (self.ids,)),
                         "MediaTek Inc. Wireless_Device")
        self.assertEqual(detector._usb_ids_name("0bda", "8812", (self.ids,)),
                         "Realtek Semiconductor Corp. RTL8812AU 802.11a/b/g/n/ac 2T2R DB WLAN Adapter")

    def test_a_product_the_vendor_does_not_list_gets_the_vendor(self):
        self.assertEqual(detector._usb_ids_name("0e8d", "ffff", (self.ids,)), "MediaTek Inc.")

    def test_a_product_id_is_not_taken_from_another_vendor(self):
        self.assertEqual(detector._usb_ids_name("0bda", "9900", (self.ids,)),
                         "Realtek Semiconductor Corp.")

    def test_unknown_vendor_or_no_file(self):
        self.assertEqual(detector._usb_ids_name("1234", "abcd", (self.ids,)), "")
        self.assertEqual(detector._usb_ids_name("0e8d", "7961", ("/nonexistent/usb.ids",)), "")


class AReadThatWaits(unittest.TestCase):
    """A fifo nobody writes to stands in for an attribute behind a held lock."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def test_it_gives_up_in_time(self):
        fifo = os.path.join(self.dir.name, "product")
        os.mkfifo(fifo)
        began = time.monotonic()
        self.assertIsNone(detector._read_bounded(fifo, limit=0.15))
        self.assertLess(time.monotonic() - began, 1.0)

    def test_an_ordinary_attribute_is_read(self):
        path = os.path.join(self.dir.name, "product")
        _write(path, "Wireless_Device\n")
        self.assertEqual(detector._read_bounded(path), "Wireless_Device")


class TheBusWithALockedDevice(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = self.dir.name
        dev = os.path.join(root, "bus", "usb", "devices", "1-1.3")
        _write(os.path.join(dev, "idVendor"), "0e8d\n")
        _write(os.path.join(dev, "idProduct"), "7961\n")
        _write(os.path.join(dev, "busnum"), "1\n")
        _write(os.path.join(dev, "devnum"), "12\n")
        os.mkfifo(os.path.join(dev, "product"))        # these two would wait for ever
        os.mkfifo(os.path.join(dev, "manufacturer"))
        intf = os.path.join(root, "bus", "usb", "devices", "1-1.3:1.3")
        _write(os.path.join(intf, "bInterfaceClass"), "ff\n")
        _write(os.path.join(intf, "bInterfaceSubClass"), "ff\n")
        self.ids = os.path.join(root, "usb.ids")
        _write(self.ids, USB_IDS)
        self._files, self._run = detector._USB_IDS_FILES, detector._run
        detector._USB_IDS_FILES = (self.ids,)
        self.ran = []
        detector._run = lambda cmd, timeout=8: self.ran.append(cmd[0]) or ""

    def tearDown(self):
        detector._USB_IDS_FILES, detector._run = self._files, self._run
        self.dir.cleanup()

    def test_the_adapter_is_found_at_once_and_named(self):
        began = time.monotonic()
        found = detector._scan_usb(DB, self.dir.name)
        took = time.monotonic() - began
        self.assertEqual([a.usb_id for a in found], ["0e8d:7961"])
        self.assertEqual(found[0].description, "MediaTek Inc. Wireless_Device")
        self.assertLess(took, 1.5, took)

    def test_no_program_that_opens_devices_is_run(self):
        detector._scan_usb(DB, self.dir.name)
        self.assertNotIn("lsusb", self.ran)
