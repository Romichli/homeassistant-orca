"""Check the app store files, setup instructions and support forms offline."""
import hashlib
from pathlib import Path
import re
import unittest
from urllib.parse import parse_qs, quote, unquote, urlsplit

import yaml


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "orca_ade"
CONFIG = yaml.safe_load((APP / "config.yaml").read_text())


class Documentation(unittest.TestCase):
    def test_app_config_is_writable_and_scoped_to_this_app(self):
        mounts = CONFIG["map"]
        self.assertIn({"type": "app_config", "read_only": False}, mounts)
        self.assertCountEqual([m["type"] for m in mounts],
                              ["homeassistant_config", "app_config", "share"])
        for guide in (ROOT / "README.md", APP / "DOCS.md"):
            self.assertIn("2026.07.1", guide.read_text())

    def test_quick_start_uses_valid_options_for_one_agent(self):
        guide = (APP / "DOCS.md").read_text()
        examples = re.findall(r"^```yaml\n(.*?)^```$", guide, re.M | re.S)
        self.assertTrue(examples)
        example = yaml.safe_load(examples[0])
        self.assertNotIn("orca_version", CONFIG["schema"])
        self.assertEqual(example.pop("install_agents"), ["codex"])
        self.assertIn("codex", CONFIG["options"]["install_agents"])
        for key in ("pairing_address", "show_pairing_on_start", "mobile_pairing", "extra_args"):
            self.assertIn(key, example)
        for key, value in example.items():
            self.assertEqual(value, CONFIG["options"][key])

    def test_options_match_manifest(self):
        table = (APP / "DOCS.md").read_text().split("## Options\n", 1)[1].split("\n## ", 1)[0]
        rows = re.findall(r"^\| `(\w+)` \| ([^|]+) \|", table, re.M)
        self.assertCountEqual([key for key, _ in rows], CONFIG["schema"])
        for key, value in rows:
            with self.subTest(option=key):
                default = CONFIG["options"].get(key, "")
                if isinstance(default, list):
                    default = "[" + ", ".join(default) + "]"
                if isinstance(default, bool):
                    default = str(default).lower()
                self.assertEqual(value, f"`{default}`" if default != "" else "—")

    def test_store_files_and_latest_release(self):
        for file in ("README.md", "DOCS.md", "icon.png", "logo.png"):
            self.assertGreater((APP / file).stat().st_size, 0)
        changelog = (APP / "CHANGELOG.md").read_text()
        self.assertEqual(re.search(r"^## (.+)$", changelog, re.M)[1], CONFIG["version"])
        self.assertIn(CONFIG["url"], (ROOT / "README.md").read_text())

    def test_local_guide_links(self):
        for page in (ROOT / "README.md", ROOT / "SECURITY.md", ROOT / "RELEASING.md",
                     APP / "README.md", APP / "DOCS.md"):
            for link in re.findall(r'\]\(([^)]+)\)', page.read_text()):
                if link.startswith("https://"):
                    continue
                with self.subTest(page=page.name, link=link):
                    path, _, anchor = link.partition("#")
                    target = page.parent / path if path else page
                    self.assertTrue(target.is_file())
                    if anchor:
                        headings = re.findall(r"^#+ (.+)$", target.read_text(), re.M)
                        self.assertIn(anchor, [h.lower().replace(" ", "-") for h in headings])

    def test_guides_link_only_to_the_current_catalog(self):
        pattern = r"(?:github[.]com|raw[.]githubusercontent[.]com|ghcr[.]io)/([\w.-]+)/homeassistant-orca\b"
        for page in [*ROOT.glob("*.md"), *APP.glob("*.md"), APP / "licenses/README.md"]:
            for owner in re.findall(pattern, unquote(page.read_text()), re.I):
                with self.subTest(page=page.name):
                    self.assertEqual(owner.lower(), "romichli")

    def test_home_assistant_install_buttons(self):
        repository = yaml.safe_load((ROOT / "repository.yaml").read_text())
        url = repository["url"]
        self.assertEqual(url, "https://github.com/Romichli/homeassistant-orca")
        self.assertEqual(CONFIG["url"], url)
        self.assertEqual(CONFIG["image"], "ghcr.io/romichli/homeassistant-orca")
        # Supervisor derives the repository ID from the exact lowercased URL.
        prefix = hashlib.sha1(url.lower().encode(), usedforsecurity=False).hexdigest()[:8]
        expected = [
            ("supervisor_add_addon_repository", "repository_url=" + quote(url, safe="")),
            ("supervisor_app", f"app={prefix}_{CONFIG['slug']}"),
        ]
        readme = (ROOT / "README.md").read_text()
        buttons = re.findall(
            r"\[!\[[^\]]+\]\(https://my\.home-assistant\.io/badges/(\w+)\.svg\)\]"
            r"\(https://my\.home-assistant\.io/redirect/(\w+)/\?([^)]*)\)", readme,
        )
        self.assertEqual(buttons, [(kind, kind, query) for kind, query in expected])

    def test_live_badges_follow_main_and_the_two_version_pins(self):
        readme = (ROOT / "README.md").read_text()
        workflow = CONFIG["url"] + "/actions/workflows/validate.yaml"
        self.assertIn(f"({workflow}/badge.svg?branch=main)]({workflow})", readme)
        badges = re.findall(r"!\[[^\]]+\]\((https://img\.shields\.io/badge/dynamic/[^)]+)\)", readme)
        self.assertEqual(len(badges), 2)
        repo = CONFIG["url"].removeprefix("https://github.com/")
        for badge, filename, kind in zip(badges, ("config.yaml", "orca-checksums.json"), ("yaml", "json")):
            parts = urlsplit(badge)
            self.assertEqual(parts.path, f"/badge/dynamic/{kind}")
            params = parse_qs(parts.query)
            self.assertEqual(params["url"], [f"https://raw.githubusercontent.com/{repo}/main/orca_ade/{filename}"])
            self.assertEqual(params["query"], ["$.version"])

    def test_issue_forms(self):
        for name in ("bug_report", "feature_request"):
            with self.subTest(form=name):
                form = yaml.safe_load((ROOT / ".github/ISSUE_TEMPLATE" / f"{name}.yml").read_text())
                self.assertTrue(form["name"] and form["description"])
                intro = form["body"][0]["attributes"]["value"]
                self.assertIn(f'{CONFIG["url"]}/blob/main/SECURITY.md', intro)
                fields = [item for item in form["body"] if item["type"] != "markdown"]
                ids = [item["id"] for item in fields]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertTrue(any(item.get("validations", {}).get("required") for item in fields))
