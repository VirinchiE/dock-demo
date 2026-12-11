import unittest

from hub import platform_info as p

OS_RELEASE = '''PRETTY_NAME="Ubuntu 24.04.3 LTS"
NAME="Ubuntu"
VERSION_ID="24.04"
ID=ubuntu
ID_LIKE=debian
'''


class PlatformInfoTest(unittest.TestCase):
    def test_os_release(self):
        self.assertEqual(p.parse_os_release(OS_RELEASE), "ubuntu 24.04")
        self.assertEqual(p.parse_os_release(""), "linux")

    def test_device_tree_model(self):
        self.assertEqual(p.hardware_from_model("Raspberry Pi Compute Module 5 Rev 1.0\x00"),
                         "raspberry_pi_cm5")
        self.assertEqual(p.hardware_from_model("Raspberry Pi 5 Model B Rev 1.0"),
                         "raspberry_pi_other")
        self.assertIsNone(p.hardware_from_model(""))

    def test_wmi_json(self):
        dell = '{\n  "Manufacturer":  "Dell Inc.",\n  "Model":  "Latitude 7420"\n}'
        self.assertEqual(p.hardware_from_wmi(dell), "dell_latitude_7420")
        for other in ('{"Manufacturer": "LENOVO", "Model": null}', "", "[]", "not json"):
            self.assertEqual(p.hardware_from_wmi(other), "generic")

    def test_windows_version(self):
        self.assertEqual(p.windows_version(26300), "Windows 11 (build 26300)")
        self.assertEqual(p.windows_version(19045), "Windows 10 (build 19045)")
        self.assertEqual(p.windows_transports(22000), ("ncm", "rndis"))
        self.assertEqual(p.windows_transports(19045), ("rndis",))

    def test_arch(self):
        self.assertEqual(p.normalize_arch("AMD64"), "x86_64")
        self.assertEqual(p.normalize_arch("aarch64"), "arm64")

    def test_supported(self):
        for target in (("windows", "Windows 11 (build 26300)", "x86_64", "dell_latitude_7420"),
                       ("linux", "ubuntu 24.04", "x86_64", "dell_latitude_7420"),
                       ("linux", "ubuntu 24.04", "arm64", "raspberry_pi_cm5")):
            self.assertTrue(p.is_supported(*target), target)
        for other in (("linux", "ubuntu 22.04", "x86_64", "dell_latitude_7420"),
                      ("linux", "ubuntu 24.04", "arm64", "raspberry_pi_other"),
                      ("windows", "Windows 11 (build 26300)", "x86_64", "generic")):
            self.assertFalse(p.is_supported(*other), other)

    def test_describe(self):
        host = p.HostProfile("windows", "Windows 11 (build 26300)", "x86_64",
                             "dell_latitude_7420", True, ("ncm", "rndis"))
        self.assertEqual(host.describe(), "Host: Windows 11 (build 26300) on dell_latitude_7420 "
                                          "x86_64, links: ncm, rndis, adb_forward")

    def test_detect_never_fails(self):
        self.assertTrue(p.detect().describe())


if __name__ == "__main__":
    unittest.main()
