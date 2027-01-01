"""Simulate publication without credentials, network or a Docker daemon."""
import hashlib
import json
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
                steps = spec["steps"]
                plain, = [s for s in steps if "--output type=docker,compression=uncompressed" in s.get("run", "")]
                self.assertIn("--bundles-only < scripts/image_inventory.py", plain["run"])
                commands = "\n".join(step.get("run", "") for step in steps)
                gate = commands.index("--bundles-only < scripts/image_inventory.py")
                smoke = "smoke_serve.sh" if workflow == "auto-update" else "bash scripts/smoke_image.sh"
                self.assertLess(gate, commands.index(smoke))
                self.assertIn("--network none", plain["run"].split("--bundles-only")[0])

    def test_pr_stages_the_target_before_either_build_without_uploading(self):
        jobs = yaml.safe_load((WORKFLOWS / "build.yaml").read_text())["jobs"]
        steps = jobs["build"]["steps"]
        self.assertEqual(steps[0]["with"]["fetch-depth"], 2)
        stage, = [s for s in steps if s.get("id") == "pr"]
        self.assertEqual(stage["if"], "github.event_name == 'pull_request' && !inputs.prepare_image")
        self.assertEqual(stage["env"]["PR_HEAD"], "${{ github.event.pull_request.head.sha }}")
        self.assertIn("git rev-parse --verify HEAD^2", stage["run"])
        self.assertIn("git diff --name-only HEAD^1 HEAD -- .github/orca-version", stage["run"])
        self.assertIn("inspect=true", stage["run"])
        self.assertEqual([s for s in steps if "update_upstream.py --apply" in s.get("run", "")], [stage])

        plain, = [s for s in steps if "docker buildx build" in s.get("run", "")]
        inspect, = [s for s in steps if "bash scripts/prepare_image.sh" in s.get("run", "")]
        self.assertEqual(plain["if"], "${{ !inputs.prepare_image && steps.pr.outputs.inspect != 'true' }}")
        self.assertEqual(inspect["if"], "inputs.prepare_image || steps.pr.outputs.inspect == 'true'")
        self.assertEqual(inspect["env"]["PREPARE_IMAGE"], "${{ inputs.prepare_image }}")
        self.assertIn("--install-tools", inspect["run"])
        smoke = next(i for i, step in enumerate(steps) if "bash scripts/smoke_image.sh" in step.get("run", ""))
        for build in (plain, inspect):
            self.assertLess(steps.index(stage), steps.index(build))
            self.assertLess(steps.index(build), smoke)
        prepare = (ROOT / "scripts/prepare_image.sh").read_text()
        self.assertIn("--network none", prepare[:prepare.index("< scripts/image_inventory.py")])
        for step in steps:
            if "upload-artifact" in step.get("uses", "") or "seal_review" in step.get("run", ""):
                self.assertEqual(step["if"], "inputs.prepare_image")
        self.assertEqual(jobs["sources"]["if"], "inputs.prepare_image")

    def test_external_actions_are_pinned_to_full_commits(self):
        for path in WORKFLOWS.glob("*.yaml"):
            for job in yaml.safe_load(path.read_text())["jobs"].values():
                for block in (job, *job.get("steps", [])):
                    action = block.get("uses", "")
                    if action and not action.startswith("./"):
                        self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}$", path.name)

    def test_automatic_jobs_cannot_push_images(self):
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
        for job, required in (
            ("lint", ("unittest discover -s tests", "shellcheck -S", "actionlint -color")),
            ("build", ("bash scripts/smoke_image.sh",)),
        ):
            steps = checks[job]["steps"]
            self.assertEqual(steps[0]["with"]["ref"], "${{ inputs.ref }}")
            self.assertIs(steps[0]["with"]["persist-credentials"], False)
            self.assertIn("git rev-parse HEAD", steps[1]["run"])
            commands = "\n".join(step.get("run", "") for step in steps)
            for check in ("python3 scripts/update_upstream.py --verify", *required):
                self.assertIn(check, commands, job)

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
                          if spec.get("permissions", {}).get("packages") == "write"], ["publish"])
        job = jobs["publish"]
        self.assertEqual(job["needs"], "review")
        self.assertEqual(job["environment"]["name"],
                         "${{ needs.review.outputs.automatic == 'true' && 'orca-patches' || 'production' }}")
        self.assertEqual(job["env"]["PUBLISH_ENV"], job["environment"]["name"])
        self.assertEqual(job["if"], "needs.review.outputs.approved != ''")
        self.assertEqual(str(workflow).count("secrets.IMAGE_REVIEW_IDENTITY"), 1)
        self.assertIn("secrets.IMAGE_REVIEW_IDENTITY", str(job))
        self.assertEqual(job["env"]["APPROVED"], "${{ needs.review.outputs.approved }}")
        steps = str(job["steps"])
        self.assertNotIn("docker buildx build", steps)
        order = ["review_candidate.sh", "publish_release.sh", "git fetch origin --tags",
                 "verify_distribution.sh", "docker/login-action", "skopeo copy --all --preserve-digests",
                 "check_public_image.sh", "promote_latest.sh", "activate_release.sh"]
        self.assertEqual(sorted(order, key=steps.index), order)


class SmokeContainers(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for folder in ("scripts", "tests", "orca_ade"):
            (self.root / folder).mkdir()
        for script in ("smoke_image.sh", "parallel.sh"):
            shutil.copy(ROOT / "scripts" / script, self.root / "scripts")
        for script in ("scripts/smoke_agents.sh", "scripts/smoke_npm_policy.sh", "tests/smoke_pinned.py"):
            (self.root / script).write_text(Path(script).stem)
        docker = self.root / "docker"
        docker.write_text("""#!/bin/bash
set -eu
if [[ $1 == image ]]; then echo verified-image; exit; fi
[[ "$*" == "run --rm "*"--platform $PLATFORM "*" verified-image "* ]]
case "${!#}" in
  */smoke_serve.sh) check=pairing ;;
  --no-pairing|--browser-ci) check=${!#} ;;
  -s|-) check=$(cat) ;;
  *) exit 2 ;;
esac
case "$check" in
  smoke_npm_policy) limit=2m; [[ "$*" == *" --network none "* ]] ;;
  smoke_pinned) limit=10m ;;
  smoke_agents) limit=20m ;;
  *) limit=8m ;;
esac
[[ "$*" == *" --entrypoint timeout verified-image -k 10s $limit "* ]]
if [[ "$*" == *" -v "* ]]; then
  [[ "$*" == *" -e ORCA_DEFAULT_VERSION=1.4.329 -v $PWD/tests/orca-1.4.329.json:/orca-checksums.json:ro "* ]]
  check="fixture-$check"
fi
echo "$check" >> calls
[[ $check != "$FAIL" ]]
""")
        docker.chmod(0o755)

    def smoke(self, arch, event, failure="", version="1.4.329"):
        (self.root / "orca_ade/orca-checksums.json").write_text(json.dumps({"version": version}))
        calls = self.root / "calls"
        calls.write_text("")
        env = dict(PATH=f"{self.root}:/usr/bin:/bin", PLATFORM=f"linux/{arch}", GITHUB_EVENT_NAME=event,
                   FAIL=failure)
        result = subprocess.run(["bash", "scripts/smoke_image.sh"], cwd=self.root, env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, not failure, result.stderr)
        return calls.read_text().splitlines()

    def test_native_coverage_in_fresh_containers(self):
        for arch in ("amd64", "arm64"):
            checks = ["pairing", "--no-pairing", "smoke_npm_policy"]
            if arch == "amd64":
                checks.append("smoke_agents")
            self.assertCountEqual(self.smoke(arch, "push"), checks)
            self.assertCountEqual(self.smoke(arch, "workflow_dispatch"), checks)
            checks.extend(["smoke_pinned", "--browser-ci"])
            self.assertCountEqual(self.smoke(arch, "pull_request"), checks)
            fixture = ["fixture-" + c for c in ("pairing", "--no-pairing", "smoke_pinned", "--browser-ci")]
            self.assertCountEqual(self.smoke(arch, "pull_request", version="1.4.328"), checks + fixture)

    def test_each_failed_check_fails_the_whole_step(self):
        for failure in ("pairing", "--no-pairing", "smoke_npm_policy", "smoke_agents",
                        "smoke_pinned", "--browser-ci", "fixture-pairing"):
            with self.subTest(failure=failure):
                self.assertIn(failure, self.smoke("amd64", "pull_request", failure, "1.4.328"))

    def test_export_and_tool_installation_must_both_succeed_before_inspection(self):
        for tool, body in {
            "git": "echo candidate",
            "sudo": 'echo "$*" >> tools\n[[ $2 != "$FAIL" ]]',
            "docker": '[[ $1 == buildx && $FAIL != export ]]',
            "python3": """if [[ $1 == scripts/update_upstream.py ]]; then echo 1.2.3-1; exit; fi
[[ $2 == scripts.check_release_privacy && $3 == image ]]
touch "$RUNNER_TEMP/inspected"
exit 42""",
        }.items():
            path = self.root / tool
            path.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
            path.chmod(0o755)
        shutil.copy(ROOT / "scripts/prepare_image.sh", self.root / "scripts")
        for failure, seal in (("update", "true"), ("install", "true"), ("export", "false"),
                              ("", "true"), ("", "false")):
            with self.subTest(failure=failure, seal=seal):
                work = self.root / f"{failure}-{seal}"
                work.mkdir()
                env = dict(PATH=f"{self.root}:/usr/bin:/bin", RUNNER_TEMP=str(work), PLATFORM="linux/amd64",
                           PREPARE_IMAGE=seal, GITHUB_REF_TYPE="branch", GITHUB_SERVER_URL="https://example.invalid",
                           GITHUB_REPOSITORY="test/repo", FAIL=failure)
                result = subprocess.run(["bash", "scripts/prepare_image.sh", "--install-tools"],
                                        env=env, cwd=self.root, timeout=10, capture_output=True)
                self.assertEqual((work / "inspected").exists(), not failure)
                self.assertEqual(result.returncode, 1 if failure else 42)
                if not failure:
                    install = (self.root / "tools").read_text().splitlines()[-1].split()
                    self.assertIn("skopeo", install)
                    self.assertEqual("age" in install, seal == "true")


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
            "age": 'cat "${!#}" > "$5"',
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
        (self.root / "scripts/update_upstream.py").write_text('print("1.2.3-1")')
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
        self.execute("publish_release", success)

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

    def test_publication_joins_both_copies_before_index_and_both_pulls_before_latest(self):
        steps = yaml.safe_load((WORKFLOWS / "publish-image.yaml").read_text())["jobs"]["publish"]["steps"]
        copy, = [step["run"] for step in steps if "skopeo copy --all" in step.get("run", "")]
        self.git("tag", "v" + self.env["VER"])
        manifests = []
        for arch, image in self.review["images"].items():
            for key in ("index", "attestation", "image"):
                name = arch if key == "image" else arch + key
                image[key] = "sha256:" + hashlib.sha256(name.encode()).hexdigest()
            manifests.extend([{"platform": {"os": "linux", "architecture": arch}, "digest": image["image"]},
                              {"platform": {"os": "unknown"}, "digest": image["attestation"]}])
        self.approve()
        (self.root / "registry").write_text(json.dumps({"manifests": manifests}))
        tool = self.root / "skopeo"
        tool.write_text("""#!/bin/bash
set -eu
case "$1" in
  inspect) cat registry; exit ;;
  copy)
    phase=push
    [[ $2 == --all && $3 == --preserve-digests ]]
    arch=${4##*/}
    arch=${arch%.tar}
    [[ $5 == "docker://ghcr.io/fixture/homeassistant-orca:$arch-$VER" ]] ;;
  --override-os)
    phase=pull
    arch=$4
    [[ "$*" == *"--src-no-creds "* ]]
    dir=${!#}
    mkdir "${dir#dir:}"
    printf %s "$arch" > "${dir#dir:}/manifest.json" ;;
  *) exit 1 ;;
esac
touch "$phase-$arch"
# Neither transfer can finish unless its sibling was also started.
for _ in {1..100}; do
  if [[ -e $phase-amd64 && -e $phase-arm64 ]]; then
    [[ $FAIL != "$phase-$arch" ]]
    exit
  fi
  sleep 0.02
done
exit 2
""")
        tool.chmod(0o755)
        for failure in ("", "push-amd64", "push-arm64", "pull-amd64", "pull-arm64"):
            with self.subTest(failure=failure):
                calls = self.root / "image-calls"
                calls.write_text("")
                for phase in ("push", "pull"):
                    for arch in self.review["images"]:
                        (self.root / f"{phase}-{arch}").unlink(missing_ok=True)
                result = subprocess.run(["bash", "-c", copy], cwd=self.root, timeout=10,
                                        env=dict(self.env, TMPDIR=str(self.root), FAIL=failure),
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, not failure, result.stderr)
                published = calls.read_text()
                self.assertEqual(":latest" in published, not failure)
                self.assertEqual(":" + self.env["VER"] in published, not failure.startswith("push"))
                for image in self.review["images"].values():
                    self.assertEqual("@" + image["index"] in published, not failure.startswith("push"))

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
