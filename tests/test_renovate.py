"""Check which pins Renovate can update without granting it release authority."""
import json
from pathlib import Path
import re
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "renovate.json").read_text())


def matches(source, path):
    """Run the repository's simple RE2 patterns with Python named groups."""
    text = (ROOT / path).read_text()
    for manager in CONFIG["customManagers"]:
        if manager["datasourceTemplate"] != source:
            continue
        if not any(re.search(p[1:-1], path) for p in manager["managerFilePatterns"]):
            continue
        for pattern in manager["matchStrings"]:
            for match in re.finditer(pattern.replace("(?<", "(?P<"), text):
                yield match.groupdict()


class Renovate(unittest.TestCase):
    def test_dependency_changes_require_review(self):
        self.assertFalse(CONFIG["automerge"])
        self.assertFalse(any(rule.get("automerge") for rule in CONFIG["packageRules"]))

    def test_pr_builds_exercise_the_proposed_orca_version(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/build.yaml").read_text())
        steps = workflow["jobs"]["build"]["steps"]
        self.assertEqual(steps[0]["with"]["fetch-depth"], 2)
        stage, = [s for s in steps if "update_upstream.py --apply" in s.get("run", "")]
        self.assertIn("github.event_name == 'pull_request'", stage["if"])
        self.assertIn("!inputs.prepare_image", stage["if"])
        self.assertEqual(stage["env"]["PR_HEAD"], "${{ github.event.pull_request.head.sha }}")
        self.assertIn('git rev-parse --verify HEAD^2', stage["run"])
        self.assertIn('git diff --name-only HEAD^1 HEAD -- .github/orca-version', stage["run"])
        build = next(i for i, s in enumerate(steps) if "docker buildx build" in s.get("run", ""))
        self.assertLess(steps.index(stage), build)

    def test_only_the_scheduled_workflow_discovers_orca(self):
        target = ".github/orca-version"
        self.assertNotIn("stablyai/orca", json.dumps(CONFIG))
        self.assertFalse(list(matches("github-releases", target)))
        workflow = yaml.safe_load((ROOT / ".github/workflows/auto-update.yaml").read_text())
        self.assertEqual(workflow.get("on", workflow.get(True))["push"], {"branches": ["main"], "paths": [target]})

    def test_npm_pins_match_the_installation_and_notices(self):
        path = "orca_ade/scripts/install-agents.sh"
        installed = list(matches("npm", path))
        self.assertCountEqual(installed, matches("npm", "orca_ade/licenses/README.md"))
        agents = re.findall(r"spec=([^ ]+)@([0-9][a-z0-9.-]*)", (ROOT / path).read_text())
        self.assertTrue(agents)
        self.assertCountEqual([(m["depName"], m["currentValue"]) for m in matches("npm", "VERSIONS.md")], agents)
        self.assertEqual(len(installed), len(re.findall(r"(?:spec=|^    )@?[a-z0-9/-]+@", (ROOT / path).read_text(), re.M)))

    def test_cli_updates_keep_both_digests(self):
        pins = list(matches("github-release-attachments", "orca_ade/Dockerfile"))
        self.assertEqual(len(pins), 2)
        self.assertEqual(len({p["currentDigest"] for p in pins}), 2)
