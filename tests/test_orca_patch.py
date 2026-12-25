"""Rehearse the scheduled path against disposable git remotes and local API fixtures."""
from contextlib import ExitStack, redirect_stdout
import hashlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import orca_patch as policy, update_upstream as pins


class ScheduledPatch(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True, stderr=subprocess.PIPE).strip()

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.callback(os.chdir, Path.cwd())
        os.chdir(root)
        for key in ("TARGET", "CONFIG", "CHECKSUMS", "DOCKERFILE", "VERSIONS", "CHANGELOG"):
            src = getattr(pins, key)
            dst = root / src.relative_to(pins.REPO)
            dst.parent.mkdir(exist_ok=True)
            shutil.copyfile(src, dst)
            stack.enter_context(patch.object(pins, key, dst))
        stack.enter_context(patch.object(pins, "REPO", root))
        self.current, self.app = pins.pins()
        pins.TARGET.write_text(f"v{self.current}\n")
        prefix, n = self.current.rsplit(".", 1)
        self.version = f"{prefix}.{int(n) + 1}"
        self.tag = "v" + self.version
        self.workflow = Path(policy.AUTO)
        self.workflow.parent.mkdir()
        self.workflow.write_text("reviewed")
        self.git("init", "--bare", "-b", "main", "remote")
        self.git("init", "-b", "main")
        self.git("config", "user.name", "github-actions[bot]")
        self.git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
        self.git("remote", "add", "origin", str(root / "remote"))
        self.git("add", "orca_ade", "VERSIONS.md", ".github")
        self.git("commit", "-m", "baseline")
        self.base = self.git("rev-parse", "HEAD")
        self.git("tag", "v" + self.app)
        self.git("push", "origin", "main")
        self.report = {"version": self.version + "-1", "images": {
            arch: dict(inventory_sha256="a"*64, debian_sha256="b"*64, additional_packages=[])
            for arch in ("amd64", "arm64")}}
        stack.enter_context(patch.object(policy, "env", dict(
            GITHUB_SHA=self.base, GITHUB_REPOSITORY=policy.REPO, GITHUB_REF="refs/heads/main",
            GITHUB_RUN_ATTEMPT="1", GITHUB_EVENT_NAME="schedule", ORCA_PATCH_BASE=self.base,
            ORCA_PATCH_INVENTORY=policy.inventory(self.report), ORCA_PATCH_RECIPIENT="age1"+"a"*58,
            IMAGE_REVIEW_RECIPIENT="age1"+"b"*58, GITHUB_OUTPUT="out", RUNNER_TEMP=".",
            GITHUB_EVENT_PATH="event", REVIEW_RUN="42")))
        upstream = "repos/" + policy.UPSTREAM
        self.release = dict(tag_name=self.tag, id=1, author=dict(id=41898282), target_commitish="main",
                            url=f"https://api.github.com/{upstream}/releases/1", draft=False,
                            prerelease=False, published_at="2026-01-01", assets=[])
        sums = b""
        for arch in pins.ARCHES:
            sums += f"{'a'*64}  orca-server-linux-{arch}.tar.gz\n".encode()
        names = ["orca-server-sha256sums.txt", "orca-server-linux-x64.tar.gz", "orca-server-linux-arm64.tar.gz",
                 f"orca-ide_{self.version}_amd64.deb", f"orca-ide_{self.version}_arm64.deb"]
        for i, name in enumerate(names):
            digest = "a"*64 if i else hashlib.sha256(sums).hexdigest()
            url = f"https://github.com/{policy.UPSTREAM}/releases/download/{self.tag}/{name}"
            self.release["assets"].append(dict(id=i, name=name, digest="sha256:"+digest, size=1, state="uploaded",
                                               uploader=dict(id=41898282), browser_download_url=url))
        self.run = dict(id=42, run_attempt=1, event="schedule", status="completed", conclusion="success",
                        path=policy.AUTO, workflow_id=465203835, head_branch="main", head_sha=self.base,
                        repository=dict(full_name=policy.REPO), head_repository=dict(full_name=policy.REPO),
                        referenced_workflows=[dict(path=f"{policy.REPO}/.github/workflows/build.yaml@{self.base}",
                                                   ref="refs/heads/main", sha=self.base)])
        names = ["check", "smoke (amd64)", "smoke (arm64)", "Prepare release commit", "review"]
        names += ["Build and test the release commit / " + n for n in
                  ("lint", "build (amd64)", "build (arm64)", "sources")]
        self.jobs = [dict(name=name, run_attempt=1, run_id=42, head_sha=self.base, conclusion="success")
                     for name in names + ["Report update failure"]]
        self.jobs[-1]["conclusion"] = "skipped"
        self.annotated = dict(sha="c"*40, tag=self.tag, object=dict(type="commit", sha="d"*40))
        responses = {
            upstream: dict(id=1183888342, full_name=policy.UPSTREAM),
            upstream+"/releases/latest": self.release, upstream+"/releases/tags/"+self.tag: self.release,
            upstream+"/git/ref/tags/"+self.tag: dict(ref="refs/tags/"+self.tag, object=dict(type="tag", sha="c"*40)),
            upstream+"/git/tags/"+"c"*40: self.annotated,
            policy.API+"/releases/latest": dict(tag_name="v"+self.app),
            policy.API+"/actions/runs/42/attempts/1/jobs?per_page=100": dict(total_count=10, jobs=self.jobs),
        }
        stack.enter_context(patch.object(policy, "api", side_effect=responses.__getitem__))
        self.pages = stack.enter_context(patch.object(policy, "pages", return_value=[]))
        stack.enter_context(patch("urllib.request.urlopen", side_effect=lambda *a, **k: BytesIO(sums)))

    def stage(self, modify=False):
        result = StringIO()
        with redirect_stdout(result):
            policy.select()
        outputs = dict(row.split("=", 1) for row in result.getvalue().splitlines())
        self.assertEqual(outputs["latest"], self.version)
        policy.env["EVIDENCE"] = outputs["evidence"]
        policy.select()
        pins.apply(self.current, self.app, self.version, json.loads(outputs["checksums"]))
        if modify:
            self.workflow.write_text("unreviewed")
        self.git("commit", "-am", f"chore: release {self.version}-1 (Orca {self.version})",
                 "-m", "Orca-Patch: " + policy.env.pop("EVIDENCE"))
        sha = self.git("rev-parse", "HEAD")
        branch = f"orca-ci/{self.version}-1/42-1"
        self.git("push", "origin", "HEAD:refs/heads/" + branch)
        self.git("checkout", "--detach", self.base)
        policy.env.update(CANDIDATE_SHA=sha, CANDIDATE_BRANCH=branch, GITHUB_EVENT_NAME="workflow_run")
        Path("event").write_text(json.dumps(dict(workflow_run=self.run)))
        Path("run.json").write_text(json.dumps(self.run))
        Path("approved/distribution").mkdir(parents=True)
        Path("approved/distribution/review.json").write_text(json.dumps(self.report))
        return sha

    def test_select_prepare_authorize_and_replay_published_history(self):
        sha = self.stage()
        policy.review()
        self.assertEqual(Path("out").read_text(), "automatic=true\n")
        self.assertEqual(pins.pins(), (self.version, self.version+"-1"))
        self.git("checkout", "--detach", "--force", sha)
        self.git("tag", self.tag+"-1")
        policy.trusted_base(sha)

    def test_changed_workflow_blocks_candidate_and_baseline_advancement(self):
        sha = self.stage(modify=True)
        with self.assertRaisesRegex(SystemExit, "generated patch"):
            policy.review()
        self.git("checkout", "--detach", "--force", sha)
        self.git("tag", self.tag+"-1")
        with self.assertRaises(SystemExit):
            policy.trusted_base(sha)

    def test_duplicate_candidate_stale_tag_and_replay(self):
        self.stage()
        with patch.dict(policy.env, GITHUB_EVENT_NAME="schedule"), self.assertRaisesRegex(SystemExit, "already exists"):
            policy.select()
        with patch.dict(policy.env, GITHUB_RUN_ATTEMPT="2"), self.assertRaises(SystemExit):
            policy.review()
        self.annotated["object"]["sha"] = "f"*40
        with self.assertRaisesRegex(SystemExit, "since smoke"):
            policy.review()

    def test_distribution_drift_keeps_manual_gate(self):
        self.report["images"]["amd64"]["additional_packages"].append(["changed", "1"])
        self.stage()
        # Do not emit a real Actions annotation from this simulated mismatch.
        with redirect_stdout(StringIO()) as output:
            policy.review()
        self.assertIn("::warning::Distribution inventory changed.", output.getvalue())
        self.assertFalse(Path("out").exists())

    def test_wrong_workflow_fork_stale_commit_missing_or_repeated_results(self):
        for bad in [dict(path="wrong"), dict(head_repository=dict(full_name="another/repo")), dict(event="push"),
                    dict(head_sha="1"*40), dict(run_attempt=2), dict(referenced_workflows=[]), dict(workflow_id=0)]:
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                policy.verify_run({**self.run, **bad}, self.base, 42)
        for bad in [dict(name="check"), dict(conclusion="skipped"), dict(head_sha="0"*40), dict(run_id=52)]:
            with patch.dict(self.jobs[1], bad), self.assertRaises(SystemExit):
                policy.verify_run(self.run, self.base, 42)

    def test_disabled_manual_pending_rejected_and_skipped(self):
        for bad in [dict(ORCA_PATCH_BASE=""), dict(ORCA_PATCH_SKIP=self.tag), dict(GITHUB_REF="refs/heads/test")]:
            with patch.dict(policy.env, bad), self.assertRaises(SystemExit):
                policy.select()
        for state in ("closed", "open"):
            self.pages.side_effect = [[dict(number=1, state=state, merged_at=None)],
                                      [dict(filename=".github/orca-version", patch="+" + self.tag)]]
            with self.assertRaisesRegex(SystemExit, "selector PR"):
                policy.select()
        pins.TARGET.write_text(self.tag + "\n")
        with self.assertRaisesRegex(SystemExit, "Manual selector"):
            policy.select()

    def test_only_stable_patch_from_expected_bot_and_complete_assets(self):
        for bad in [dict(tag_name="v999.1.1"), dict(tag_name="v1.2.3-beta"), dict(prerelease=True),
                    dict(draft=True), dict(author=dict(id=1)), dict(assets=self.release["assets"][:-1])]:
            with self.subTest(bad=bad), patch.dict(self.release, bad), self.assertRaises(SystemExit):
                policy.select()
        with patch.dict(self.release, tag_name="v"+self.current), redirect_stdout(StringIO()) as result:
            policy.select()
        self.assertEqual(result.getvalue(), "update=false\n")
