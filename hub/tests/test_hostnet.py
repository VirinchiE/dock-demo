import json
import unittest

from hub import hostnet

ROUTE = json.dumps([
    {"dst": "default", "gateway": "192.168.145.81", "protocol": "dhcp", "metric": 900, "flags": []},
    {"dst": "192.168.145.0/24", "protocol": "kernel", "scope": "link", "prefsrc": "192.168.145.254"},
])
ADDR = json.dumps([{"ifname": "usb0", "addr_info": [
    {"family": "inet", "local": "192.168.145.254", "prefixlen": 24},
    {"family": "inet6", "local": "fe80::1", "prefixlen": 64}]}])
ADDR_V6_ONLY = json.dumps([{"ifname": "usb0", "addr_info": [{"family": "inet6", "local": "fe80::1"}]}])

NODE_ADDR = """1: lo: <LOOPBACK,UP> mtu 65536
    inet 127.0.0.1/8 scope host lo
30: rndis0: <BROADCAST,UP> mtu 1500
    inet 192.168.145.81/24 brd 192.168.145.255 scope global rndis0
"""
WIFI = {"InterfaceDescription": "Intel(R) Wi-Fi 6 AX201 160MHz", "gw": "192.168.100.1"}
RNDIS = {"InterfaceDescription": "Remote NDIS based Internet Sharing Device", "gw": "192.168.145.81"}


class LinuxTest(unittest.TestCase):
    def test_interface_by_driver(self):
        drivers = {"wlp0s20f3": "iwlwifi", "enx02aabbccddee": "rndis_host", "usb0": "cdc_ncm"}
        self.assertEqual(hostnet.find_interface(drivers, "rndis_host"), "enx02aabbccddee")
        self.assertEqual(hostnet.find_interface(drivers, "cdc_ncm"), "usb0")
        self.assertIsNone(hostnet.find_interface({"wlp0s20f3": "iwlwifi"}, "cdc_ncm"))

    def test_route(self):
        self.assertEqual(hostnet.parse_route(ROUTE), "192.168.145.81")
        for empty in ("", "[]", "[{}]", 'Cannot find device "usb0"'):
            self.assertIsNone(hostnet.parse_route(empty))

    def test_addr(self):
        self.assertTrue(hostnet.has_ipv4(ADDR))
        self.assertFalse(hostnet.has_ipv4(ADDR_V6_ONLY))
        self.assertFalse(hostnet.has_ipv4(""))


class WindowsTest(unittest.TestCase):
    def test_several_adapters(self):
        self.assertEqual(hostnet.parse_gateway(json.dumps([WIFI, RNDIS]), "Remote NDIS"), "192.168.145.81")

    def test_one_adapter(self):
        self.assertEqual(hostnet.parse_gateway(json.dumps(RNDIS), "Remote NDIS"), "192.168.145.81")
        self.assertIsNone(hostnet.parse_gateway(json.dumps(WIFI), "Remote NDIS"))

    def test_no_gateway_yet(self):
        self.assertIsNone(hostnet.parse_gateway(json.dumps({**RNDIS, "gw": None}), "Remote NDIS"))
        self.assertIsNone(hostnet.parse_gateway("", "Remote NDIS"))


class NodeAddressTest(unittest.TestCase):
    def test_tablet_address(self):
        self.assertEqual(hostnet.parse_ip_addr(NODE_ADDR), "192.168.145.81")
        self.assertIsNone(hostnet.parse_ip_addr("1: lo:\n    inet 127.0.0.1/8 scope host lo"))


if __name__ == "__main__":
    unittest.main()
