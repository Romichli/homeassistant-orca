"""Rehearse the scheduled path against disposable git remotes and local API fixtures."""
from contextlib import redirect_stdout
import hashlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import urllib.request
from unittest.mock import patch

from scripts import orca_patch as policy, preview_patch as preview, update_upstream as pins


class PatchFixture(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True, stderr=subprocess.PIPE).strip()

    def checkout(self, baseline=None, target=None):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(root)
        for key in ("TARGET", "CONFIG", "CHECKSUMS", "DOCKERFILE", "VERSIONS", "CHANGELOG"):
            src = getattr(pins, key)
            dst = root / src.relative_to(pins.REPO)
            dst.parent.mkdir(exist_ok=True)
            shutil.copyfile(src, dst)
            self.enterContext(patch.object(pins, key, dst))
        self.enterContext(patch.object(pins, "REPO", root))
        if baseline:
            # Synthetic inputs, independent of the history available in shallow CI checkouts.
            current, app = pins.pins()
            pins.CHANGELOG.write_text("# Changelog\n")
            checksums = json.loads(pins.CHECKSUMS.read_text())
            checksums.update(version=baseline, browser={})
            pins.apply(current, app, baseline, checksums)
        self.current, self.app = pins.pins()
        pins.TARGET.write_text(f"v{self.current}\n")
        prefix, n = self.current.rsplit(".", 1)
        self.version = target or f"{prefix}.{int(n) + 1}"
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
        self.enterContext(patch.object(policy, "env", dict(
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
        self.responses = {
            upstream: dict(id=1183888342, full_name=policy.UPSTREAM),
            upstream+"/releases/latest": self.release, upstream+"/releases/tags/"+self.tag: self.release,
            upstream+"/git/ref/tags/"+self.tag: dict(ref="refs/tags/"+self.tag, object=dict(type="tag", sha="c"*40)),
            upstream+"/git/tags/"+"c"*40: self.annotated,
            policy.API+"/releases/latest": dict(tag_name="v"+self.app),
            policy.API+"/actions/runs/42/attempts/1/jobs?per_page=100": dict(total_count=10, jobs=self.jobs),
        }
        self.enterContext(patch.object(policy, "api", side_effect=self.responses.__getitem__))
        self.pages = self.enterContext(patch.object(policy, "pages", return_value=[]))
        self.enterContext(patch("urllib.request.urlopen", side_effect=lambda *a, **k: BytesIO(sums)))


class ScheduledPatch(PatchFixture):
    def setUp(self):
        self.checkout()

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


def encode(doc):
    return json.dumps(doc).encode()


def digest(doc):
    return hashlib.sha256(encode(doc)).hexdigest()


class PatchPreview(PatchFixture):
    def record(self, version, commit, run):
        images = {}
        for arch, inventory in self.report["images"].items():
            images[arch] = dict(inventory, arch=arch, commit=commit, archive_sha256="b"*64, sbom_sha256="c"*64,
                                **{k: "sha256:"+"d"*64 for k in ("image", "config", "attestation", "index", "docker_id")})
        return dict(version=version, commit=commit, run=run, images=images, sealed=True, sources_sha256="e"*64)

    def publish_fixture(self, doc):
        tag = "v" + doc["version"]
        self.responses[policy.API+"/git/ref/tags/"+tag] = dict(object=dict(sha=doc["commit"]))
        self.responses[policy.API+"/releases/tags/"+tag] = dict(
            tag_name=tag, published_at="2026-01-01", draft=False, prerelease=False,
            body=f"<!-- Approved distribution {digest(doc)} -->",
            assets=[dict(name=f"orca-sources-{doc['version']}.tar", state="uploaded",
                         digest="sha256:"+doc["sources_sha256"])])

    def prepare(self, *, merge=False, intervening=False, tamper=None, baseline="1.4.327", target=None):
        self.checkout(baseline, target)
        self.old = self.record(self.app, self.base, "41")
        self.publish_fixture(self.old)
        if intervening:
            self.workflow.write_text("changed")
            Path("orca_ade/start_orca.py").write_text("changed")
            self.git("add", "orca_ade", ".github")
            self.git("commit", "-m", "Startup and workflow changes")
        base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-b", "selector")
        pins.TARGET.write_text(self.tag+"\n")
        self.git("commit", "-am", "Select Orca")
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "main")
        self.git("merge", "--no-ff" if merge else "--ff-only", "selector")
        merged = self.git("rev-parse", "HEAD")
        pins.apply(self.current, self.app, self.version, pins.upstream_checksums(self.version, self.release))
        if tamper:
            tamper()
        self.git("commit", "-am", f"chore: release {self.version}-1 (Orca {self.version})")
        child = self.git("rev-parse", "HEAD")
        self.new = self.record(self.version+"-1", child, "42")
        self.git("checkout", "--detach", self.base)

        repo = dict(id=1, full_name=policy.REPO)
        self.pr = dict(number=12, merged_at="2026-01-01", merge_commit_sha=merged,
                       user=dict(type="Bot", login="renovate[bot]"),
                       base=dict(repo=repo, sha=base, ref="main"), head=dict(repo=repo, sha=head))
        tested = "1"*40
        self.validation = dict(id=43, workflow_id=465203841, event="pull_request", run_attempt=1,
                               head_sha=head, repository=repo, head_repository=repo, conclusion="success",
                               status="completed", path=".github/workflows/validate.yaml",
                               referenced_workflows=[dict(sha=tested, ref="refs/pull/12/merge",
                                                          path=f"{policy.REPO}/.github/workflows/build.yaml@{tested}")])
        self.tested = dict(sha=tested, tree=dict(sha=preview.tree(merged)), parents=[dict(sha=base), dict(sha=head)])
        self.pr_jobs = [dict(name="build / "+job, run_id=43, run_attempt=1, head_sha=head, status="completed",
                             conclusion="skipped" if job == "sources" else "success")
                        for job in ("lint", "build (amd64)", "build (arm64)", "sources")]
        self.run.update(repository=repo, event="push", head_sha=merged)
        self.run["referenced_workflows"][0].update(sha=merged, path=f"{policy.REPO}/.github/workflows/build.yaml@{merged}")
        for job in self.jobs:
            job["head_sha"] = merged
        origin = dict(id=42, head_sha=merged, head_branch="main", repository_id=1, head_repository_id=1)
        self.artifacts = [dict(id=i, name=name, digest="sha256:"+"a"*64, expired=False, workflow_run=origin)
                          for i, name in enumerate(("distribution", "review-amd64", "review-arm64"), 1)]
        self.main = dict(sha=merged)
        self.push = dict(self.validation, id=44, event="push", head_sha=merged, head_branch="main",
                         referenced_workflows=self.run["referenced_workflows"])
        self.push_runs = dict(total_count=2, workflow_runs=[self.push, self.run])
        self.push_jobs = [dict(job, run_id=44, head_sha=merged) for job in self.pr_jobs]
        self.tag_query = policy.API+"/git/matching-refs/tags/"+self.tag+"-1"
        self.responses.update({policy.API+"/"+key: value for key, value in {
            "git/ref/heads/main": dict(object=self.main),
            "git/matching-refs/tags/"+self.tag+"-1": [],
            "actions/runs?event=push&head_sha="+merged: self.push_runs,
            "actions/runs/44/attempts/1/jobs?per_page=100": dict(total_count=4, jobs=self.push_jobs),
            f"git/ref/heads/orca-ci/{self.version}-1/42-1": dict(object=dict(sha=child)),
            "commits/"+merged+"/pulls": [self.pr],
            "git/commits/"+tested: self.tested,
            "actions/runs?event=pull_request&head_sha="+head: dict(total_count=1, workflow_runs=[self.validation]),
            "actions/runs/43/attempts/1/jobs?per_page=100": dict(total_count=4, jobs=self.pr_jobs),
            "actions/runs/42": self.run,
            "actions/runs/42/artifacts": dict(total_count=3, artifacts=self.artifacts),
        }.items()})
        self.enterContext(patch.object(preview, "public", policy.api))

    def result(self, replay=False, *, gh_membership=False):
        return preview.preview(encode(self.old), encode(self.new), digest(self.old),
                               None if replay else digest(self.new), gh_membership=gh_membership)

    def hidden_member(self):
        self.prepare(merge=True, intervening=True)
        self.pr.update(id=87, user=dict(type="User", id=31, login="example"), author_association="CONTRIBUTOR")
        return dict(self.pr, author_association="MEMBER")

    def test_membership_is_opt_in_and_only_one_fixed_get(self):
        public = preview.public
        member = self.hidden_member()
        with patch.object(preview, "gh_run") as gh:
            self.assertEqual(self.result()[0], "BLOCK")
            gh.assert_not_called()
            anonymous = policy.api.call_args_list.copy()
            policy.api.reset_mock()

        checksum = urllib.request.urlopen

        def unsigned(url, *, timeout):
            # A bare URL carries no custom authentication headers.
            self.assertIsInstance(url, str)
            if url.startswith("https://api.github.com/"):
                return BytesIO(encode(policy.api(url.removeprefix("https://api.github.com/"))))
            self.assertEqual(url, f"https://github.com/{policy.UPSTREAM}/releases/download/{self.tag}/orca-server-sha256sums.txt")
            return checksum(url, timeout=timeout)

        self.enterContext(patch.object(preview, "public", public))
        self.enterContext(patch("urllib.request.urlopen", side_effect=unsigned))

        def request(argv, **kwargs):
            self.assertEqual(argv, ["/usr/bin/gh", "api", "--hostname", "github.com", "--method", "GET",
                                    f"{policy.API}/commits/{self.pr['merge_commit_sha']}/pulls"])
            self.assertEqual(kwargs["cwd"], "/")
            self.assertTrue(kwargs["check"])
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            self.assertFalse(kwargs.get("shell"))
            self.assertEqual(set(kwargs["env"]), {"HOME", "PATH", "GH_PROMPT_DISABLED", "GH_NO_UPDATE_NOTIFIER"})
            return subprocess.CompletedProcess(argv, 0, stdout=encode([member]))

        with patch.object(preview, "trusted_gh", return_value=Path("/usr/bin/gh")), \
                patch.object(preview, "gh_run", side_effect=request) as gh:
            self.assertEqual(self.result(gh_membership=True), ("REVIEW", "intervening commits since the trusted release"))
            gh.assert_called_once()
            self.assertEqual(policy.api.call_args_list[:len(anonymous)], anonymous)
            self.assertIn(policy.API + "/actions/runs/44/attempts/1/jobs?per_page=100",
                          [c.args[0] for c in policy.api.call_args_list])
            with patch.dict(self.push_jobs[2], conclusion="failure"):
                self.assertEqual(self.result(gh_membership=True)[0], "BLOCK")

    def test_no_authenticated_request_for_bot_known_member_other_role_or_bad_merge(self):
        self.prepare()
        with patch.object(preview, "trusted_gh") as gh:
            self.assertEqual(self.result(gh_membership=True)[0], "ELIGIBLE")
            self.pr.update(user=dict(type="User", id=31, login="example"), id=87, author_association="MEMBER")
            self.assertEqual(self.result(gh_membership=True)[0], "ELIGIBLE")
            self.pr["author_association"] = "NONE"
            self.assertEqual(self.result(gh_membership=True)[0], "BLOCK")
            self.pr["author_association"] = "CONTRIBUTOR"
            with patch.dict(self.pr["head"], sha="bad"):
                self.assertEqual(self.result(gh_membership=True)[0], "BLOCK")
            with patch.dict(self.pr["user"], id=None):
                self.assertEqual(self.result(gh_membership=True)[0], "BLOCK")
            gh.assert_not_called()

    def test_untrusted_installation_or_ambiguous_public_pr_never_starts_gh(self):
        self.hidden_member()
        local = Path.cwd() / ".local/bin/gh"
        local.parent.mkdir(parents=True)
        local.write_text("untrusted")
        with patch.object(Path, "home", return_value=Path.cwd()), patch.object(preview, "gh_run") as gh:
            self.assertEqual(self.result(gh_membership=True)[0], "BLOCK")
            gh.assert_not_called()
        key = policy.API + "/commits/" + self.pr["merge_commit_sha"] + "/pulls"
        self.responses[key].append(dict(self.pr, merged_at=None))
        with patch.object(preview, "trusted_gh") as gh:
            self.assertEqual(self.result(gh_membership=True)[0], "BLOCK")
            gh.assert_not_called()

    def test_conflicting_hidden_membership_or_failed_lookup_blocks(self):
        member = self.hidden_member()
        changed = [dict(number=99), dict(id=88), dict(merge_commit_sha=self.base),
                   dict(head=dict(member["head"], sha=self.base)), dict(base=dict(member["base"], ref="other")),
                   dict(user=dict(member["user"], id=32)), dict(user=dict(member["user"], login="another")),
                   dict(author_association="OWNER"), dict(author_association="COLLABORATOR")]
        replies = [[], [member, member], [self.pr], *[[dict(member, **update)] for update in changed]]
        with patch.object(preview, "trusted_gh", return_value=Path("/usr/bin/gh")), \
                patch.object(preview, "gh_run") as gh:
            for data in [b"invalid", *map(encode, replies)]:
                gh.return_value = subprocess.CompletedProcess([], 0, stdout=data)
                self.assertEqual(self.result(gh_membership=True)[0], "BLOCK")
            for error in (OSError("private"), subprocess.TimeoutExpired("private", 20),
                          subprocess.CalledProcessError(1, "private")):
                gh.side_effect = error
                decision, reason = self.result(gh_membership=True)
                self.assertEqual(decision, "BLOCK")
                self.assertNotIn("private", reason)

    def test_synthetic_327_to_328_fast_forward_and_replay(self):
        self.prepare()
        self.pr.update(user=dict(type="User"), author_association="MEMBER")
        with patch.dict(os.environ, GITHUB_OUTPUT="out"), redirect_stdout(StringIO()) as output:
            self.assertEqual(self.result()[0], "ELIGIBLE")
            self.publish_fixture(self.new)
            self.responses[self.tag_query] = [dict(ref="refs/tags/"+self.tag+"-1", object=dict(sha=self.new["commit"]))]
            self.assertEqual(self.result()[0], "BLOCK")
            self.assertEqual(self.result(replay=True)[0], "ELIGIBLE")
        with patch.dict(self.new, sources_sha256="9"*64):
            self.assertEqual(self.result(replay=True)[0], "BLOCK")
        self.assertFalse(Path("out").exists())
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        self.assertEqual(self.git("diff", "HEAD"), "")

    def test_main_validation_is_separate_even_on_fast_forward(self):
        self.prepare()
        self.assertEqual(self.push["head_sha"], self.validation["head_sha"])
        self.assertEqual(self.result()[0], "ELIGIBLE")
        for target, change in (
                (self.push_runs, dict(total_count=1, workflow_runs=[self.run])),
                (self.push_runs, dict(workflow_runs=[self.push, self.push.copy()])),
                (self.push, dict(event="pull_request")), (self.push, dict(head_branch="other")),
                (self.push, dict(status="in_progress")), (self.push, dict(conclusion="failure")),
                (self.push, dict(run_attempt=2)), (self.push, dict(head_sha=self.base)),
                (self.push, dict(referenced_workflows=self.validation["referenced_workflows"])),
                (self.push_jobs[1], dict(conclusion="failure")), (self.push_jobs[2], dict(status="queued")),
                (self.push_jobs[2], dict(run_id=43)), (self.push_jobs[2], dict(name="build / build (amd64)")),
                (self.push_jobs[1], dict(head_sha=self.base)), (self.push_jobs[-1], dict(conclusion="success"))):
            with self.subTest(change=change), patch.dict(target, change):
                self.assertEqual(self.result()[0], "BLOCK")
        self.push_jobs.pop()
        self.assertEqual(self.result()[0], "BLOCK")

    def test_target_tag_must_be_provably_absent_for_live_preview(self):
        self.prepare(merge=True)
        for response in ([dict(object=dict(sha=self.base))], None, {}):
            with patch.dict(self.responses, {self.tag_query: response}):
                self.assertEqual(self.result()[0], "BLOCK")
        del self.responses[self.tag_query]
        self.assertEqual(self.result()[0], "BLOCK")
        self.responses[self.tag_query] = []
        self.git("tag", self.tag+"-1", self.new["commit"])
        self.assertEqual(self.result()[0], "BLOCK")
        self.publish_fixture(self.new)
        self.responses[policy.API+"/git/ref/tags/"+self.tag+"-1"]["object"]["sha"] = self.base
        self.assertEqual(self.result(replay=True)[0], "BLOCK")

    def test_clean_merge_and_inventory_drift(self):
        self.prepare(merge=True)
        self.assertEqual(self.result()[0], "ELIGIBLE")
        for field, value in (("debian_sha256", "9"*64), ("inventory_sha256", "9"*64),
                             ("additional_packages", [["another", "1"]])):
            with patch.dict(self.new["images"]["arm64"], {field: value}):
                self.assertEqual(self.result()[0], "REVIEW")

    def test_foreign_stale_failed_and_missing_evidence(self):
        self.prepare()
        for target, change in (
                (self.pr, dict(merged_at=None)), (self.pr["head"], dict(repo=dict(full_name="another/repo"))),
                (self.pr["user"], dict(login="other[bot]")), (self.validation, dict(run_attempt=2)),
                (self.tested["tree"], dict(sha="0"*40)), (self.pr_jobs[1], dict(conclusion="failure")),
                (self.run, dict(path="other")), (self.jobs[2], dict(conclusion="failure")),
                (self.jobs[-2], dict(conclusion="skipped")), (self.main, dict(sha=self.base)),
                (self.artifacts[1], dict(expired=True)), (self.artifacts[2]["workflow_run"], dict(repository_id=2)),
                (self.new, dict(sealed=False)), (self.new, dict(images={})), (self.new, dict(version=self.app)),
                (self.new, dict(version="1.4.328-beta-1")), (self.new, dict(sources_sha256="")),
                (self.release, dict(prerelease=True)), (self.release["assets"][-1], dict(uploader=dict(id=0))),
                (self.release["assets"][1], dict(digest="sha256:"+"f"*64))):
            with self.subTest(change=change), patch.dict(target, change):
                self.assertEqual(self.result()[0], "BLOCK")
        self.assertEqual(preview.preview(encode(self.old), encode(self.new), digest(self.old), "0"*64)[0], "BLOCK")
        self.assertEqual(preview.preview(encode(self.old), encode(self.new), "0"*64)[0], "BLOCK")
        with patch.object(preview, "public", side_effect=ValueError("::warning::untrusted")):
            decision, reason = self.result()
            self.assertEqual(decision, "BLOCK")
            self.assertNotIn("untrusted", reason)

    def test_unexpected_workflow_in_generated_commit_blocks_even_with_other_changes(self):
        self.prepare(intervening=True, tamper=lambda: self.workflow.write_text("unexpected"))
        self.assertEqual(self.result()[0], "BLOCK")

    def test_changed_mode(self):
        self.prepare(tamper=lambda: pins.DOCKERFILE.chmod(0o755))
        self.assertEqual(self.result()[0], "BLOCK")

    def test_same_files_but_wrong_content(self):
        self.prepare(tamper=lambda: pins.CHANGELOG.write_text("unexpected"))
        self.assertEqual(self.result()[0], "BLOCK")

    def test_synthetic_329_to_330_intervening_changes(self):
        self.prepare(merge=True, intervening=True, baseline="1.4.329")
        self.assertEqual(self.result(), ("REVIEW", "intervening commits since the trusted release"))

    def test_minor(self):
        self.prepare(target="1.5.0")
        self.assertEqual(self.result(), ("REVIEW", "major or minor upgrade"))
