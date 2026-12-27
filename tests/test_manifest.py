"""Check app permissions, defaults and translations in local and CI test runs."""
from pathlib import Path
import unittest

import yaml


APP = Path(__file__).resolve().parents[1] / "orca_ade"
CONFIG = yaml.safe_load((APP / "config.yaml").read_text())


class Manifest(unittest.TestCase):
    def test_only_expected_writable_mounts(self):
        self.assertCountEqual(CONFIG["map"], [
            {"type": name, "read_only": False}
            for name in ("homeassistant_config", "app_config", "share")
        ])

    def test_core_access_without_extra_host_privileges(self):
        self.assertEqual(CONFIG["hassio_role"], "homeassistant")
        self.assertIs(CONFIG["hassio_api"], True)
        self.assertIs(CONFIG["homeassistant_api"], True)
        for key in ("privileged", "full_access", "docker_api", "host_pid", "host_network",
                    "host_ipc", "host_dbus", "host_uts", "devices", "usb", "uart",
                    "kernel_modules", "udev", "devicetree", "gpio", "auth_api"):
            self.assertFalse(CONFIG.get(key), key)

    def test_network_and_opt_in_defaults(self):
        self.assertEqual(CONFIG["ports"], {"6768/tcp": 6768})
        self.assertFalse(CONFIG["options"]["extra_args"])
        self.assertNotIn("claude", CONFIG["options"]["install_agents"])
        self.assertIs(CONFIG["options"]["enable_browser"], False)
        self.assertEqual(CONFIG["schema"]["enable_browser"], "bool")

    def test_app_yaml_and_translation_keys(self):
        translations = APP / "translations"
        self.assertTrue((translations / "en.yaml").is_file())
        self.assertGreaterEqual(len(list(translations.glob("*.yaml"))), 21)
        for path in APP.rglob("*.yaml"):
            with self.subTest(path=path.relative_to(APP)):
                data = yaml.safe_load(path.read_text())
                if path.parent == translations:
                    self.assertEqual(set(data["configuration"]), set(CONFIG["schema"]))
                    self.assertEqual(set(data["network"]), set(CONFIG["ports"]))
