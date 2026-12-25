"""Rehearse both sides of the production gate with a local repository and mock artifacts."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]


class Deployment(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env,
                                       text=True, stderr=subprocess.PIPE).strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        self.env = dict(PATH=f"{root}:/usr/bin:/bin", HOME=tmp.name, RUNNER_TEMP=tmp.name,
                        GITHUB_REPOSITORY="fixture/app", GITHUB_SERVER_URL="https://example.org",
                        GITHUB_REF_NAME="main", REVIEW_RUN="42")
        for key in ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT", "GITHUB_ENV"):
            self.env[key] = str(root / key)
        shutil.copytree(ROOT / "scripts", root / "scripts")
        (root / "scripts/update_upstream.py").write_text('print("version=1.2.3-1")')
        (root / "orca_ade").mkdir()
        for path in ["VERSIONS.md", "orca_ade/Dockerfile", "orca_ade/CHANGELOG.md", "orca_ade/orca-checksums.json"]:
            (root / path).touch()
        config = root / "orca_ade/config.yaml"
        config.write_text('version: "1.2.2-1"\n')
        self.git("init", "--bare", "-b", "main", "remote")
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.org")
        self.git("remote", "add", "origin", str(root / "remote"))
        self.git("add", "orca_ade", "scripts", "VERSIONS.md")
        self.git("commit", "-m", "base")
        self.git("push", "origin", "main")
        self.env["GITHUB_SHA"] = self.git("rev-parse", "HEAD")
        config.write_text('version: "1.2.3-1"\n')
        (root / "scripts/update_upstream.py").write_text("raise SystemExit(1)")
        self.git("commit", "-am", "candidate")
        self.sha = self.git("rev-parse", "HEAD")
        self.git("push", "origin", "HEAD:refs/heads/orca-ci/1.2.3-1/42-1",
                 "HEAD:refs/heads/release-candidate/1.2.3-1")
        self.git("checkout", "--detach", self.env["GITHUB_SHA"])
        gh = root / "gh"
        gh.write_text("""#!/bin/bash
case "$2" in
  */runs/42) cat meta ;;
  */runs/42/artifacts) cat files ;;
  */artifacts/*/zip) cutpath=${2%/zip}; cat "${cutpath##*/}.zip" ;;
  *) exit 1 ;;
esac
""")
        gh.chmod(0o755)
        self.meta = dict(id=42, head_repository={"full_name": "fixture/app"}, conclusion="success",
                         path=".github/workflows/auto-update.yaml", event="workflow_dispatch", head_branch="main",
                         head_sha=self.env["GITHUB_SHA"])
        self.review = dict(run="42", commit=self.sha, version="1.2.3-1", sealed=True,
                           images={a: dict(arch=a, commit=self.sha, image="sha256:" + "1"*64)
                                   for a in ("amd64", "arm64")})
        self.files = []
        for i, name in enumerate(("distribution", "review-amd64", "review-arm64")):
            archive = root / f"{i}.zip"
            with zipfile.ZipFile(archive, "w") as z:
                if i == 0:
                    z.writestr("review.json", json.dumps(self.review))
                z.writestr("candidate.tar.age" if i else "sources.tar.age", "fixture")
            self.files.append(dict(name=name, id=i, expired=False,
                                   digest="sha256:"+hashlib.sha256(archive.read_bytes()).hexdigest()))

    def check(self, success=True):
        if (self.root / "approved").exists():
            shutil.rmtree(self.root / "approved")
        for f in self.files:
            f["workflow_run"] = dict(id=42, head_sha=self.meta["head_sha"])
        (self.root / "meta").write_text(json.dumps(self.meta))
        (self.root / "files").write_text(json.dumps(dict(total_count=len(self.files), artifacts=self.files)))
        p = subprocess.run(["bash", "scripts/review_candidate.sh"], cwd=self.root, env=self.env,
                           text=True, capture_output=True, timeout=15)
        self.assertEqual(p.returncode == 0, success, p.stderr)

    def test_dispatch_and_approval_use_the_same_files(self):
        self.check()
        outputs = dict(line.split("=", 1) for line in (self.root / "GITHUB_OUTPUT").read_text().splitlines())
        self.assertEqual(outputs["candidate"], self.sha)
        self.env.update(EXPECTED_ARTIFACTS=outputs["artifacts"], EXPECTED_CANDIDATE=self.sha,
                        APPROVED=outputs["digest"])
        self.check()
        self.assertIn("CANDIDATE_BRANCH=orca-ci/1.2.3-1/42-1", (self.root / "GITHUB_ENV").read_text())
        self.files[1]["id"] = 999
        self.check(False)

    def test_target_merge_only_prepares_from_main(self):
        self.meta["event"] = "push"
        self.check()
        self.meta["head_branch"] = "renovate/stablyai-orca"
        self.check(False)
        self.meta.update(event="pull_request", head_branch="main")
        self.check(False)

    def test_app_revision_push_and_rejected_inputs(self):
        self.meta.update(path=".github/workflows/prepare-image.yaml", event="push",
                         head_branch="release-candidate/1.2.3-1", head_sha=self.sha)
        self.check()
        self.meta["event"] = "pull_request"
        self.check(False)
        self.meta["event"] = "push"
        self.files[0]["expired"] = True
        self.check(False)
        self.files[0]["expired"] = False
        self.files[0]["digest"] = "sha256:" + "0"*64
        self.check(False)

    def test_no_update_does_not_request_a_deployment(self):
        self.files.clear()
        self.check()
        self.assertFalse((self.root / "GITHUB_OUTPUT").exists())
