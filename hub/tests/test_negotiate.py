import unittest

from hub import negotiate as n

WIN11, WIN10, LINUX = ("ncm", "rndis"), ("rndis",), ("ncm", "rndis")
LENOVO = {"profile": "lenovo_tb310xu", "supported_transports": ["rndis"], "can_switch_usb": False}
IMX95 = {"profile": "nxp_imx95", "supported_transports": ["ncm", "rndis"], "can_switch_usb": True}


class CandidatesTest(unittest.TestCase):
    CASES = [
        # name, host, node profile, gadget HAL, forced, expected order
        ("Win11 + Lenovo", WIN11, LENOVO, "V1_1", "auto", ["rndis", "adb_forward"]),
        ("Win10 + Lenovo", WIN10, LENOVO, "V1_1", "auto", ["rndis", "adb_forward"]),
        ("Ubuntu + Lenovo", LINUX, LENOVO, "V1_1", "auto", ["rndis", "adb_forward"]),
        ("CM5 + i.MX95", LINUX, IMX95, "V1_2", "auto", ["ncm", "rndis", "adb_forward"]),
        ("Win10 + i.MX95", WIN10, IMX95, "V1_2", "auto", ["rndis", "adb_forward"]),
        ("i.MX95, HAL unknown: trust profile", LINUX, IMX95, "unknown", "auto", ["ncm", "rndis", "adb_forward"]),
        ("i.MX95, HAL too old", LINUX, IMX95, "V1_1", "auto", ["rndis", "adb_forward"]),
        ("no node app, HAL V1_1", WIN11, {}, "V1_1", "auto", ["rndis", "adb_forward"]),
        ("no node app, HAL unknown", WIN11, {}, "unknown", "auto", ["rndis", "adb_forward"]),
        ("no node app, HAL V2_0", WIN11, {}, "V2_0", "auto", ["ncm", "rndis", "adb_forward"]),
        ("broken profile", WIN11, {"supported_transports": "x"}, "V1_1", "auto", ["rndis", "adb_forward"]),
        ("host has no USB network links", (), LENOVO, "V1_1", "auto", ["adb_forward"]),
        ("forced: nothing else is tried", WIN10, LENOVO, "V1_1", "ncm", ["ncm"]),
    ]

    def test_order(self):
        for name, host, profile, hal, forced, expected in self.CASES:
            with self.subTest(name):
                self.assertEqual(n.candidates(host, profile, hal, forced), expected)


class ExplainTest(unittest.TestCase):
    def test_lenovo(self):
        self.assertEqual(
            n.explain("rndis", WIN11, "Windows 11", LENOVO, "V1_1"),
            "Transport: rndis (node supports only rndis; USB mode switched by the hub over adb)")

    def test_ncm_not_possible(self):
        line = n.explain("rndis", WIN10, "Windows 10", IMX95, "V1_1")
        self.assertIn("node prefers ncm but gadget HAL is V1_1; host Windows 10 has no NCM", line)

    def test_failures_and_forced(self):
        self.assertIn("ncm failed", n.explain("rndis", LINUX, "ubuntu", IMX95, "V1_2", failed=["ncm"]))
        self.assertIn("forced", n.explain("ncm", WIN11, "Windows 11", LENOVO, "V1_1", forced="ncm"))


class ParsingTest(unittest.TestCase):
    def test_broadcast(self):
        out = ('Broadcasting: Intent { act=com.demo.node.GET_PROFILE flg=0x400000 }\n'
               'Broadcast completed: result=0, data="{"profile":"lenovo_tb310xu","sdk":33}"')
        self.assertEqual(n.parse_broadcast(out), {"profile": "lenovo_tb310xu", "sdk": 33})

    def test_broadcast_without_answer(self):
        for out in ("Broadcast completed: result=0", "", 'result=0, data="oops"', 'result=0, data="[1]"',
                    "error: device not found"):
            self.assertEqual(n.parse_broadcast(out), {})

    def test_gadget_hal(self):
        for text, expected in (("V1_1", False), ("V1_2", True), ("V2_0", True), ("unknown", None), ("", None)):
            self.assertEqual(n.ncm_capable(text), expected, text)

    def test_usb_mode(self):
        self.assertTrue(n.usb_mode_matches("rndis", "rndis"))
        self.assertTrue(n.usb_mode_matches("ncm,adb", "ncm"))
        self.assertTrue(n.usb_mode_matches("", "charging"))
        self.assertFalse(n.usb_mode_matches("rndis", "charging"))
        self.assertFalse(n.usb_mode_matches("", "ncm"))


if __name__ == "__main__":
    unittest.main()
