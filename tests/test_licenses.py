"""Check the license inventory against the current app build and install scripts."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "orca_ade"
NOTICES = APP / "licenses"
INDEX = (NOTICES / "README.md").read_text()


class Licenses(unittest.TestCase):
    def test_notices_are_available_in_the_build_context(self):
        self.assertEqual((ROOT / "LICENSE").read_bytes(), (NOTICES / "LICENSE").read_bytes())
        self.assertIn("COPY licenses/ /usr/share/doc/orca-ade/", (APP / "Dockerfile").read_text())
        paths = {p for p in re.findall(r"\]\(([^)]+)\)", INDEX) if not p.startswith("https://")}
        self.assertTrue({"LICENSE", "Apache-2.0", "yaml-NOTICE", "Orca-MIT"} <= paths)
        for name in paths:
            with self.subTest(notice=name):
                self.assertTrue((NOTICES / name).read_bytes().strip())

    def test_cli_release_has_reviewed_notices(self):
        docker = (APP / "Dockerfile").read_text()
        pins = re.findall(r"HA_ARCH=(\w+); +HA_VERSION=([0-9.]+); HA_SHA=([0-9a-f]{64}) ", docker)
        self.assertCountEqual([arch for arch, _, _ in pins], ["amd64", "aarch64"])
        version = pins[0][1]
        self.assertEqual(pins[1][1], version)
        self.assertNotEqual(pins[0][2], pins[1][2])
        self.assertIn("home-assistant/cli/releases/download/${HA_VERSION}/ha_${HA_ARCH}", docker)
        self.assertIn(f"Home Assistant CLI {version}]", INDEX)
        self.assertIn("Copyright 2011-2016 Canonical Ltd.", (NOTICES / "yaml-NOTICE").read_text())

    def test_all_direct_npm_pins_match_the_inventory(self):
        installer = (APP / "scripts/install-agents.sh").read_text()
        actual = set(re.findall(r"(?:spec=|^    )(@?[a-z0-9/-]+)@([0-9][a-z0-9.-]*)", installer, re.M))
        recorded = set(re.findall(r"^\| \[([^]]+)\]\(https://[^)]+\) \| ([^ ]+) \|", INDEX, re.M))
        self.assertIn("@anthropic-ai/claude-code", dict(actual))
        self.assertEqual(recorded, actual)
