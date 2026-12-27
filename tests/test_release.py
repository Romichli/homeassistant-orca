"""Simulate publication without credentials, network or a Docker daemon."""
from contextlib import chdir
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

from scripts import publisher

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
                commands = "\n".join(step.get("run", "") for step in spec["steps"])
                gate = commands.index("--bundles-only < scripts/image_inventory.py")
                self.assertLess(gate, commands.index("smoke_serve.sh"))
                self.assertIn("--network none", commands[:gate])

    def test_external_actions_are_pinned_to_full_commits(self):
        for path in WORKFLOWS.glob("*.yaml"):
            for job in yaml.safe_load(path.read_text())["jobs"].values():
                for block in (job, *job.get("steps", [])):
                    action = block.get("uses", "")
                    if action and not action.startswith("./"):
                        self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}$", path.name)

    def test_only_published_images_are_used_and_automatic_jobs_cannot_push(self):
        manifest = yaml.safe_load((ROOT / "orca_ade/config.yaml").read_text())
        self.assertEqual(manifest["image"], "ghcr.io/romichli/homeassistant-orca")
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
        self.assertTrue(jobs["release"]["with"]["prepare_image"])
        self.assertIn("release", jobs["review"]["needs"])
        self.assertNotIn("publish", jobs)
        self.assertNotIn("refs/heads/main ", str(jobs["bump"]))
        for forbidden in ("publish_release.sh", "activate_release.sh", "refs/tags/", "gh release create"):
            self.assertNotIn(forbidden, str(jobs))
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
        sources = yaml.safe_load((WORKFLOWS / "build.yaml").read_text())["jobs"]["sources"]
        self.assertCountEqual(sources["needs"], ["lint", "build"])
        self.assertEqual(sources["steps"][1]["with"]["ref"], "${{ inputs.ref }}")
        self.assertEqual(sources["steps"][3]["env"]["EXPECTED_SHA"], "${{ inputs.ref }}")
        self.assertNotIn("$GITHUB_SHA", (ROOT / "scripts/prepare_sources.sh").read_text())

    def test_ghcr_defaults_to_protected_production(self):
        workflow = yaml.safe_load((WORKFLOWS / "publish-image.yaml").read_text())
        # PyYAML resolves an unquoted YAML 1.1 'on' key to True.
        triggers = workflow.get("on", workflow.get(True))
        self.assertEqual(list(triggers), ["workflow_run"])
        self.assertEqual(triggers["workflow_run"]["types"], ["completed"])
        self.assertCountEqual(triggers["workflow_run"]["workflows"],
                              ["Auto-update upstream", "Prepare app images"])
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        preparation = yaml.safe_load((WORKFLOWS / "prepare-image.yaml").read_text())
        self.assertEqual(preparation["permissions"], {"contents": "read"})
        self.assertTrue(preparation["jobs"]["verify"]["with"]["prepare_image"])
        jobs = workflow["jobs"]
        self.assertIn("head_repository.full_name == github.repository", jobs["review"]["if"])
        self.assertIn("github.ref == 'refs/heads/main'", jobs["review"]["if"])
        self.assertEqual(jobs["review"]["permissions"], {"contents": "read", "actions": "read", "pull-requests": "read"})
        self.assertIn("failure()", jobs["notify"]["if"])
        self.assertCountEqual(jobs["notify"]["needs"], set(jobs) - {"notify"})
        self.assertEqual([name for name, spec in jobs.items()
                          if spec.get("permissions", {}).get("packages") == "write"], ["publish", "manual"])
        job = jobs["publish"]
        self.assertEqual(job["needs"], "review")
        self.assertEqual(job["environment"]["name"],
                         "${{ needs.review.outputs.automatic == 'true' && 'orca-patches' || 'production' }}")
        self.assertEqual(job["env"]["PUBLISH_ENV"], job["environment"]["name"])
        self.assertEqual(job["if"], "needs.review.outputs.approved != '' && vars.PUBLISHER_CLIENT_ID != ''")
        self.assertEqual(job["permissions"]["contents"], "read")
        self.assertEqual(job["permissions"]["id-token"], "write")
        self.assertIs(job["steps"][0]["with"]["persist-credentials"], False)
        manual = jobs["manual"]
        self.assertEqual(manual["environment"], "production")
        self.assertEqual(manual["if"], "needs.review.outputs.approved != '' && "
                         "needs.review.outputs.automatic != 'true' && vars.PUBLISHER_CLIENT_ID == ''")
        self.assertNotIn("id-token", manual["permissions"])
        for key in ("steps", "concurrency", "env", "needs"):
            self.assertEqual(job[key], manual[key])
        self.assertEqual(str(job).count("secrets.IMAGE_REVIEW_IDENTITY"), 1)
        self.assertIn("secrets.IMAGE_REVIEW_IDENTITY", str(job))
        self.assertEqual(job["env"]["APPROVED"], "${{ needs.review.outputs.approved }}")
        steps = str(job["steps"])
        self.assertNotIn("docker buildx build", steps)
        order = ["review_candidate.sh", "publish_release.sh", "publisher.py sources", "git fetch origin --tags",
                 "verify_distribution.sh", "docker login", "skopeo copy --all --preserve-digests",
                 "check_public_image.sh", "promote_latest.sh", "publisher.py catalog"]
        self.assertEqual(sorted(order, key=steps.index), order)


class Publish(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {
            "PATH": f"{self.root}:/usr/bin:/bin", "HOME": tmp.name,
            "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "Fixture/homeassistant-orca",
            "GITHUB_REPOSITORY_OWNER": "Fixture", "VER": "1.2.3-1", "GITHUB_REF_NAME": "orca-ci/1.2.3-1/42-1",
            "RUNNER_TEMP": tmp.name, "REVIEW_RUN": "42", "IDENTITY": "fixture",
        }
        shutil.copytree(ROOT / "scripts", self.root / "scripts")
        (self.root / "orca_ade").mkdir()
        (self.root / "orca_ade/CHANGELOG.md").write_text("# Log\n## 1.2.3-1\n- Update\n## 0.1.0-1\n- Old\n")
        for tool, body in {
            "age": 'read -r _ && cat "${!#}" > "$5"',
            "docker": 'echo "$*" >> image-calls',
            "gh": '''case "$2" in
  view) test -e released && jq -Rs '{body:.,isPrerelease:true}' released ;;
  edit) test -e released && touch stable ;;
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
        config = self.root / "orca_ade/config.yaml"
        config.write_text('version: "1.2.2-2"\n')
        self.git("add", "orca_ade/config.yaml")
        self.git("commit", "-m", "base")
        self.git("push", "origin", "main")
        self.git("checkout", "--detach")
        config.write_text('version: "1.2.3-1"\n')
        self.git("commit", "-am", "candidate")
        self.git("push", "origin", "HEAD:refs/heads/" + self.env["GITHUB_REF_NAME"])
        self.env["GITHUB_SHA"] = self.git("rev-parse", "HEAD")
        (self.root / "scripts/update_upstream.py").write_text('print("version=1.2.3-1")')
        self.run_meta = dict(id=42, conclusion="success", head_branch="main", event="schedule",
                             head_repository={"full_name": self.env["GITHUB_REPOSITORY"]},
                             head_sha=self.git("rev-parse", "origin/main"), path=".github/workflows/auto-update.yaml")
        dist = self.root / "approved/distribution"
        dist.mkdir(parents=True)
        (dist / "sources.tar.age").write_bytes(b"fixture")
        self.review = dict(commit=self.env["GITHUB_SHA"], run="42", sealed=True, version="1.2.3-1",
                           sources_sha256=hashlib.sha256(b"fixture").hexdigest(), images={"amd64": {}, "arm64": {}})
        # These lifecycle tests use tiny stand-ins for decrypted tar files.
        # The dedicated privacy tests exercise real archive parsing.
        (self.root / "scripts/check_release_privacy.py").write_text(
            "from pathlib import Path\nimport sys\n"
            "sys.exit(int(Path('block-' + sys.argv[1]).exists()))\n")
        for arch in self.review["images"]:
            path = self.root / "approved" / ("review-" + arch)
            path.mkdir()
            (path / "candidate.tar.age").write_bytes(arch.encode())
            self.review["images"][arch]["archive_sha256"] = hashlib.sha256(arch.encode()).hexdigest()
        self.approve()

    def test_privacy_failure_prevents_even_tag_creation(self):
        (self.root / "allow-release").touch()
        for kind in ("image", "publish", "notes"):
            flag = self.root / ("block-" + kind)
            flag.touch()
            self.publish(False)
            flag.unlink()
            self.assertNotIn("refs/tags/", self.git("ls-remote", "--refs", "origin"))
            self.assertFalse((self.root / "released").exists())

    def approve(self):
        data = json.dumps(self.review).encode()
        (self.root / "approved/distribution/review.json").write_bytes(data)
        self.env["APPROVED"] = hashlib.sha256(data).hexdigest()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env,
                                       text=True, stderr=subprocess.PIPE).strip()

    def execute(self, script, success):
        result = subprocess.run(["bash", "scripts/" + script + ".sh"], cwd=self.root, env=self.env,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, success, result.stderr)

    def prepare(self, success=True):
        (self.root / "run.json").write_text(json.dumps(self.run_meta))
        self.execute("check_preparation", success)

    def publish(self, success=True):
        result = subprocess.run(["bash", "-ec", "bash scripts/publish_release.sh && bash scripts/create_release.sh"],
                                cwd=self.root, env=self.env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, success, result.stderr)

    def check_notes(self):
        notes = (self.root / "released").read_text()
        self.assertIn("- Update\n", notes)
        self.assertNotIn("- Old", notes)
        self.assertIn("Home Assistant OS", notes)
        base = "https://github.com/Fixture/homeassistant-orca/blob/v1.2.3-1/"
        for path in ("README.md#install", "README.md#security", "orca_ade/DOCS.md"):
            self.assertIn(f"]({base}{path})", notes)

    def test_only_successful_preparation_of_this_base_and_branch(self):
        self.prepare()
        for key, bad in (("conclusion", "failure"), ("head_sha", self.env["GITHUB_SHA"]),
                         ("event", "pull_request"), ("id", 1), ("path", "other.yaml")):
            saved = self.run_meta[key]
            self.run_meta[key] = bad
            self.prepare(False)
            self.run_meta[key] = saved
        branch = self.env["GITHUB_REF_NAME"] = "release-candidate/manual"
        self.git("push", "origin", "HEAD:refs/heads/" + branch)
        self.prepare(False)
        self.run_meta.update(head_sha=self.env["GITHUB_SHA"], event="workflow_dispatch",
                             path=".github/workflows/prepare-image.yaml", head_branch=branch)
        self.prepare()

    def test_production_uses_main_scripts_but_releases_the_candidate(self):
        candidate = self.env["GITHUB_SHA"]
        self.git("checkout", "--detach", "origin/main")
        self.env.update(CANDIDATE_SHA=candidate, CANDIDATE_BRANCH=self.env["GITHUB_REF_NAME"],
                        GITHUB_SHA=self.git("rev-parse", "HEAD"), GITHUB_REF_NAME="main")
        self.prepare()
        (self.root / "allow-release").touch()
        self.publish()
        self.git("fetch", "origin", "--tags")
        self.assertEqual(self.git("rev-parse", "v1.2.3-1"), candidate)
        self.execute("activate_release", True)
        self.assertEqual(self.git("rev-parse", "origin/main"), candidate)
        self.assertNotIn("orca-ci/", self.git("ls-remote", "--refs", "origin"))

    def test_patch_identity_and_remote_refs_are_checked_before_tagging(self):
        candidate = self.env["GITHUB_SHA"]
        self.git("checkout", "--detach", "origin/main")
        self.env.update(CANDIDATE_SHA=candidate, CANDIDATE_BRANCH=self.env["GITHUB_REF_NAME"],
                        GITHUB_SHA=self.git("rev-parse", "HEAD"), GITHUB_REF_NAME="main",
                        PUBLISH_ENV="orca-patches", ORCA_PATCH_RECIPIENT="patch")
        keygen = self.root / "age-keygen"
        keygen.write_text("#!/bin/bash\nread -r value && echo \"$value\"\n")
        keygen.chmod(0o755)
        (self.root / "allow-release").touch()
        self.publish(False)
        self.assertNotIn("refs/tags/", self.git("ls-remote", "--refs", "origin"))
        self.env["IDENTITY"] = "patch"
        self.publish()
        self.assertIn(candidate + "\trefs/tags/v1.2.3-1", self.git("ls-remote", "--refs", "origin"))
        self.publish(False)

    def test_isolated_writes_check_scope_and_verified_files(self):
        candidate = self.env["GITHUB_SHA"]
        self.git("checkout", "--detach", "origin/main")
        self.env.update(CANDIDATE_SHA=candidate, CANDIDATE_BRANCH=self.env["GITHUB_REF_NAME"],
                        GITHUB_SHA=self.git("rev-parse", "HEAD"), GITHUB_REF_NAME="main",
                        GITHUB_REPOSITORY=publisher.REPO, GITHUB_REPOSITORY_ID="42",
                        GITHUB_REF="refs/heads/main", GITHUB_WORKFLOW_REF=publisher.WORKFLOW,
                        GITHUB_EVENT_NAME="workflow_run", PUBLISH_ENV="production", GITHUB_JOB="publish",
                        PUBLISHER_CLIENT_ID="fixture", ACTIONS_ID_TOKEN_REQUEST_TOKEN="synthetic",
                        ACTIONS_ID_TOKEN_REQUEST_URL="https://test.actions.githubusercontent.com/issue?job=test")
        (self.root / "allow-release").touch()
        responses = [{"value": "fixture"}, dict(id=1, permissions=dict(contents="write"),
                     account=dict(login=publisher.REPO.split("/")[0]), repository_selection="selected",
                     suspended_at=None), dict(token="synthetic", permissions=dict(contents="write"),
                                              repositories=[dict(id=42)]), None]
        with chdir(self.root), patch.object(publisher, "request") as request:
            self.execute("publish_release", True)
            request.side_effect = PermissionError()
            with self.assertRaises(PermissionError):
                publisher.publish("sources", self.env)
            request.side_effect = responses * 3
            Path("release-notes.md").write_text("changed")
            with self.assertRaises(subprocess.CalledProcessError):
                publisher.publish("sources", self.env)
            self.assertNotIn("refs/tags/", self.git("ls-remote", "--refs", "origin"))
            self.execute("publish_release", True)
            publisher.publish("sources", self.env)
            self.git("fetch", "origin", "--tags")
            publisher.publish("catalog", self.env)
            self.assertEqual(self.git("rev-parse", "origin/main"), candidate)
            self.assertEqual(self.git("rev-parse", "v1.2.3-1"), candidate)
            self.assertTrue(Path("stable").exists())

    def test_manual_release_removes_only_the_published_candidate(self):
        branch = "release-candidate/1.2.3-1"
        self.git("push", "origin", "HEAD:refs/heads/" + branch)
        self.env["CANDIDATE_BRANCH"] = branch
        (self.root / "allow-release").touch()
        self.publish()
        self.git("fetch", "origin", "--tags")
        self.execute("activate_release", True)
        self.execute("activate_release", True)
        refs = self.git("ls-remote", "--refs", "origin")
        self.assertNotIn(branch, refs)
        self.assertIn(self.env["GITHUB_REF_NAME"], refs)
        self.assertIn(self.env["GITHUB_SHA"] + "\trefs/heads/main", refs)
        self.assertIn(self.env["GITHUB_SHA"] + "\trefs/tags/v1.2.3-1", refs)
        self.assertTrue((self.root / "stable").exists())

    def test_failed_release_edit_keeps_branch_until_activation_retry(self):
        self.publish(False)  # Tag exists, but the release API is unavailable.
        self.git("fetch", "origin", "--tags")
        self.execute("activate_release", False)
        branch = self.env["GITHUB_REF_NAME"]
        self.assertIn(branch, self.git("ls-remote", "--heads", "origin"))
        (self.root / "released").touch()
        self.execute("activate_release", True)
        self.assertNotIn(branch, self.git("ls-remote", "--heads", "origin"))

    def test_push_during_release_edit_survives_cleanup(self):
        (self.root / "allow-release").touch()
        self.publish()
        self.git("fetch", "origin", "--tags")
        with (self.root / "gh").open("a") as gh:
            gh.write('set -e\n'
                     'git ls-remote --exit-code origin "refs/heads/$GITHUB_REF_NAME"\n'
                     'git commit --allow-empty -m "new work"\n'
                     'git push origin "HEAD:refs/heads/$GITHUB_REF_NAME"\n')
        self.execute("activate_release", True)
        refs = self.git("ls-remote", "--heads", "origin")
        self.assertIn(self.git("rev-parse", "HEAD") + "\trefs/heads/" + self.env["GITHUB_REF_NAME"], refs)
        self.assertIn(self.env["GITHUB_SHA"] + "\trefs/heads/main", refs)

    def test_missing_remote_tag_prevents_cleanup_even_with_a_local_tag(self):
        (self.root / "allow-release").touch()
        self.publish()
        self.git("fetch", "origin", "--tags")
        with (self.root / "gh").open("a") as gh:
            gh.write('git push origin :refs/tags/v1.2.3-1\n')
        self.execute("activate_release", True)
        refs = self.git("ls-remote", "--refs", "origin")
        self.assertNotIn("refs/tags/v1.2.3-1", refs)
        self.assertIn(self.env["GITHUB_REF_NAME"], refs)

    def test_changed_candidate_blocks_activation_before_catalog_update(self):
        (self.root / "allow-release").touch()
        self.publish()
        self.git("fetch", "origin", "--tags")
        self.git("commit", "--allow-empty", "-m", "new work")
        self.git("push", "origin", "HEAD:refs/heads/" + self.env["GITHUB_REF_NAME"])
        self.git("checkout", "--detach", self.env["GITHUB_SHA"])
        before = self.git("ls-remote", "--refs", "origin")
        self.execute("activate_release", False)
        self.assertEqual(self.git("ls-remote", "--refs", "origin"), before)
        self.assertFalse((self.root / "stable").exists())

    def test_activation_rejects_an_unrelated_branch_even_at_the_same_commit(self):
        (self.root / "allow-release").touch()
        self.publish()
        self.git("fetch", "origin", "--tags")
        for branch in ("release-candidate/1.2.3-2", "orca-ci/1.2.3-1/43-1", "feature/work"):
            with self.subTest(branch=branch):
                self.git("push", "origin", "HEAD:refs/heads/" + branch)
                self.env["CANDIDATE_BRANCH"] = branch
                before = self.git("ls-remote", "--refs", "origin")
                self.execute("activate_release", False)
                self.assertEqual(self.git("ls-remote", "--refs", "origin"), before)

    def test_corrupt_or_unapproved_sources_cannot_create_a_tag(self):
        self.env["APPROVED"] = "0"*64
        self.publish(False)
        self.review["commit"] = "a"*40
        self.approve()
        self.publish(False)
        self.review["commit"] = self.env["GITHUB_SHA"]
        self.approve()
        (self.root / "approved/distribution/sources.tar.age").write_bytes(b"wrong")
        self.publish(False)
        self.assertNotIn("refs/tags/", self.git("ls-remote", "--refs", "origin"))

    def test_retry_after_release_api_failure_leaves_catalog_unchanged_until_activation(self):
        self.prepare()
        self.publish(False)
        refs = self.git("ls-remote", "--refs", "origin")
        self.assertIn("orca-ci/", refs)
        self.assertIn(self.run_meta["head_sha"] + "\trefs/heads/main", refs)
        self.assertIn(self.env["GITHUB_SHA"] + "\trefs/tags/v1.2.3-1", refs)
        (self.root / "allow-release").touch()
        self.git("fetch", "origin", "--tags")
        self.publish()
        self.publish()
        self.check_notes()
        self.assertFalse((self.root / "stable").exists())
        self.review["images"]["amd64"] = {"image": "another candidate"}
        self.approve()
        self.publish(False)
        self.execute("activate_release", True)
        self.execute("activate_release", True)
        refs = self.git("ls-remote", "--refs", "origin")
        self.assertNotIn("orca-ci/", refs)
        self.assertIn(self.env["GITHUB_SHA"] + "\trefs/heads/main", refs)
        self.assertTrue((self.root / "stable").exists())

    def test_anonymous_pulls_must_match_index_and_both_reviewed_manifests(self):
        tool = self.root / "skopeo"
        tool.write_text("""#!/bin/bash
set -eu
if [[ $1 == inspect ]]; then
  [[ $2 == --no-creds ]]
  printf index
  exit
fi
[[ "$*" == *"--src-no-creds docker://test:1.2.3-1"* ]]
dir="${!#}"
mkdir "${dir#dir:}"
printf %s "$4" > "${dir#dir:}/manifest.json"
""")
        tool.chmod(0o755)
        for arch in self.review["images"]:
            self.review["images"][arch]["image"] = "sha256:" + hashlib.sha256(arch.encode()).hexdigest()
        self.approve()
        digest = "sha256:" + hashlib.sha256(b"index").hexdigest()
        def pull(expected):
            return subprocess.run(["bash", "scripts/check_public_image.sh", "test", "1.2.3-1", expected],
                                  cwd=self.root, env=dict(self.env, TMPDIR=str(self.root)),
                                  capture_output=True, timeout=10).returncode
        self.assertEqual(pull(digest), 0)
        self.assertNotEqual(pull("sha256:" + "0"*64), 0)
        self.review["images"]["arm64"] = self.review["images"]["amd64"]
        self.approve()
        self.assertNotEqual(pull(digest), 0)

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
        self.git("checkout", "--detach", "origin/" + self.env["GITHUB_REF_NAME"])
        self.prepare(False)
        self.execute("activate_release", False)
        refs = self.git("ls-remote", "--refs", "origin")
        self.assertIn(self.env["GITHUB_REF_NAME"], refs)
        self.assertNotIn("refs/tags/", refs)
        self.assertFalse((self.root / "image-calls").exists())
