"""Simulate publication without credentials, network or a Docker daemon."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"


class ReleaseWorkflows(unittest.TestCase):
    def test_candidate_and_release_run_on_native_architectures(self):
        for workflow, job in (("auto-update", "smoke"), ("build", "build")):
            with self.subTest(workflow=workflow):
                spec = yaml.safe_load((WORKFLOWS / f"{workflow}.yaml").read_text())["jobs"][job]
                self.assertCountEqual(spec["strategy"]["matrix"]["arch"], ["amd64", "arm64"])
                self.assertIn("matrix.arch == 'arm64' && 'ubuntu-24.04-arm'", spec["runs-on"])
                self.assertNotIn("setup-qemu-action", str(spec["steps"]))

    def test_external_actions_are_pinned_to_full_commits(self):
        for path in WORKFLOWS.glob("*.yaml"):
            for job in yaml.safe_load(path.read_text())["jobs"].values():
                for block in (job, *job.get("steps", [])):
                    action = block.get("uses", "")
                    if action and not action.startswith("./"):
                        self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}$", path.name)

    def test_local_builds_have_no_registry_access(self):
        manifest = yaml.safe_load((ROOT / "orca_ade/config.yaml").read_text())
        self.assertNotIn("image", manifest)
        for name in ("validate", "auto-update", "build"):
            with self.subTest(name=name):
                source = (WORKFLOWS / f"{name}.yaml").read_text()
                for forbidden in ("packages:", "ghcr.io", "docker/login-action", "publish-image.yaml",
                                  "promote_latest.sh", "push: true", "--push"):
                    self.assertNotIn(forbidden, source)

    def test_release_builds_the_candidate_before_publishing(self):
        jobs = yaml.safe_load((WORKFLOWS / "auto-update.yaml").read_text())["jobs"]
        self.assertIn("smoke", jobs["bump"]["needs"])
        self.assertEqual(jobs["release"]["uses"], "./.github/workflows/build.yaml")
        ref = "${{ needs.bump.outputs.release_ref }}"
        self.assertEqual(jobs["release"]["with"]["ref"], ref)
        self.assertIn("release", jobs["publish"]["needs"])
        self.assertEqual(jobs["publish"]["steps"][0]["with"]["ref"], ref)
        self.assertEqual(jobs["notify"]["if"], "failure()")
        self.assertCountEqual(jobs["notify"]["needs"], set(jobs) - {"notify"})
        checks = yaml.safe_load((WORKFLOWS / "build.yaml").read_text())["jobs"]
        for job in ("lint", "build"):
            steps = checks[job]["steps"]
            self.assertEqual(steps[0]["with"]["ref"], "${{ inputs.ref }}")
            self.assertIs(steps[0]["with"]["persist-credentials"], False)
            self.assertIn("git rev-parse HEAD", steps[1]["run"])
        lint = "\n".join(step.get("run", "") for step in checks["lint"]["steps"])
        for check in ("unittest discover", "shellcheck -S", "actionlint -color", "yaml.safe_load", "--verify"):
            self.assertIn(check, lint)
        build = checks["build"]
        self.assertCountEqual(build["strategy"]["matrix"]["arch"], ["amd64", "arm64"])
        commands = "\n".join(step.get("run", "") for step in build["steps"])
        for check in ("--verify", "--load", "smoke_serve.sh", "smoke_npm_policy.sh", "smoke_agents.sh"):
            self.assertIn(check, commands)

    def test_smoke_and_release_use_the_same_pins(self):
        jobs = yaml.safe_load((WORKFLOWS / "auto-update.yaml").read_text())["jobs"]
        self.assertEqual(jobs["check"]["outputs"]["checksums"], "${{ steps.v.outputs.checksums }}")
        smoke = jobs["smoke"]["steps"][-1]
        bump = jobs["bump"]["steps"][-1]
        for step in (smoke, bump):
            self.assertEqual(step["env"]["CHECKSUMS"], "${{ needs.check.outputs.checksums }}")
            self.assertIn("orca_ade/orca-checksums.json", step["run"])
        self.assertIn('--expected-checksums "$CHECKSUMS"', bump["run"])
        publish = jobs["publish"]["steps"][-1]
        self.assertEqual(publish["env"]["EXPECTED_SHA"], jobs["release"]["with"]["ref"])
        self.assertIn("git rev-parse HEAD", publish["run"])
        self.assertIn("update_upstream.py --verify", publish["run"])

    def test_ghcr_requires_manual_opt_in(self):
        workflow = yaml.safe_load((WORKFLOWS / "publish-image.yaml").read_text())
        # PyYAML resolves an unquoted YAML 1.1 'on' key to True.
        triggers = workflow.get("on", workflow.get(True))
        self.assertEqual(list(triggers), ["workflow_dispatch"])
        publish = triggers["workflow_dispatch"]["inputs"]["publish"]
        self.assertEqual(publish["type"], "boolean")
        self.assertIs(publish["default"], False)
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        jobs = workflow["jobs"]
        self.assertEqual(jobs["verify"]["uses"], "./.github/workflows/build.yaml")
        self.assertTrue(jobs["verify"]["with"]["prepare_image"])
        self.assertEqual(jobs["sources"]["needs"], "verify")
        self.assertEqual([name for name, spec in jobs.items()
                          if spec.get("permissions", {}).get("packages") == "write"], ["promote"])
        promotion = jobs["promote"]
        self.assertIn("inputs.publish == true &&", promotion["if"])
        self.assertIn("refs/heads/main", promotion["if"])
        steps = str(promotion["steps"])
        self.assertLess(steps.index("verify_distribution.sh"), steps.index("docker/login-action"))
        self.assertNotIn("build-push-action", steps)
        self.assertNotIn("docker buildx build", steps)
        self.assertIn("skopeo copy --all --preserve-digests", steps)
        self.assertIn("inputs.review_sha256", steps)
        self.assertIn("inputs.review_run", steps)


class Publish(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {
            "PATH": f"{self.root}:/usr/bin:/bin", "HOME": tmp.name,
            "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "Fixture/homeassistant-orca",
            "GITHUB_REPOSITORY_OWNER": "Fixture", "VER": "1.2.3-1", "BRANCH": "orca-ci/1-1",
        }
        shutil.copytree(ROOT / "scripts", self.root / "scripts")
        (self.root / "orca_ade").mkdir()
        (self.root / "orca_ade/CHANGELOG.md").write_text("# Log\n## 1.2.3-1\n- Update\n## 0.1.0-1\n- Old\n")
        for tool, body in {
            "docker": 'echo "$*" >> image-calls',
            "gh": '''case "$2" in
  view) test -e released ;;
  create) test -f allow-release && cat "${!#}" > released ;;
  *) exit 1 ;;
esac''',
        }.items():
            (self.root / tool).write_text("#!/bin/bash\n" + body + "\n")
            (self.root / tool).chmod(0o755)
        self.git("init", "--bare", "-b", "main", "remote")
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.org")
        self.git("remote", "add", "origin", str(self.root / "remote"))
        self.git("commit", "--allow-empty", "-m", "base")
        self.git("push", "origin", "main")
        self.git("checkout", "--detach")
        self.git("commit", "--allow-empty", "-m", "candidate")
        self.git("push", "origin", "HEAD:refs/heads/orca-ci/1-1")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env,
                                       text=True, stderr=subprocess.PIPE).strip()

    def publish(self, success):
        result = subprocess.run(["bash", "scripts/publish_release.sh"], cwd=self.root, env=self.env,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, success, result.stderr)

    def check_notes(self):
        notes = (self.root / "released").read_text()
        self.assertIn("- Update\n", notes)
        self.assertNotIn("- Old", notes)
        self.assertIn("Home Assistant OS", notes)
        base = "https://github.com/Fixture/homeassistant-orca/blob/v1.2.3-1/"
        for path in ("README.md#install", "README.md#security", "orca_ade/DOCS.md"):
            self.assertIn(f"]({base}{path})", notes)

    def test_rerun_after_release_api_failure(self):
        self.publish(False)
        self.assertFalse((self.root / "image-calls").exists())
        refs = self.git("ls-remote", "--refs", "origin")
        self.assertNotIn("orca-ci/", refs)
        for ref in ("heads/main", "tags/v1.2.3-1"):
            self.assertIn(self.git("rev-parse", "HEAD") + "\trefs/" + ref, refs)
        (self.root / "allow-release").touch()
        self.publish(True)
        self.check_notes()
        self.assertFalse((self.root / "image-calls").exists())

    def test_release_and_retry_keep_the_same_tag_without_docker(self):
        (self.root / "allow-release").touch()
        self.publish(True)
        self.git("fetch", "origin", "--tags")
        self.publish(True)
        self.assertEqual(self.git("rev-parse", "v1.2.3-1"), self.git("rev-parse", "HEAD"))
        self.check_notes()
        self.assertFalse((self.root / "image-calls").exists())

    def test_manual_promotion_targets_the_checked_index_by_digest(self):
        digest = "sha256:" + "a" * 64
        self.git("tag", "v" + self.env["VER"])
        subprocess.run(["bash", "scripts/promote_latest.sh", self.env["VER"], digest],
                       cwd=self.root, env=self.env, check=True, capture_output=True, timeout=15)
        image = "ghcr.io/fixture/homeassistant-orca"
        self.assertEqual((self.root / "image-calls").read_text().strip(),
                         f"buildx imagetools create -t {image}:latest {image}@{digest}")

    def test_concurrent_main_update_prevents_tag_and_promotion(self):
        self.git("checkout", "main")
        self.git("commit", "--allow-empty", "-m", "concurrent change")
        self.git("push", "origin", "main")
        self.git("checkout", "--detach", "origin/orca-ci/1-1")
        self.publish(False)
        refs = self.git("ls-remote", "--refs", "origin")
        self.assertIn("orca-ci/1-1", refs)
        self.assertNotIn("refs/tags/", refs)
        self.assertFalse((self.root / "image-calls").exists())
