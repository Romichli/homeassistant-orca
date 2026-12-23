"""One-off migration guardrails. No key generation, network or deployment."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import yaml
from scripts import migration_session as session, session_proof as proof, inspect_session as scan
from scripts.check_release_privacy import digest


CANDIDATE = "1" * 40
MAIN = "2" * 40
PREP = "30"
SESSION = "40"
RUN = dict(event="workflow_dispatch", head_sha=MAIN, head_branch="main", id=40,
           head_repository={"full_name": session.PROJECT}, actor={"id": 13900396},
           run_attempt=1, path=".github/workflows/inspect-migration.yaml",
           display_title="Inspect migration " + CANDIDATE, status="completed", conclusion="success")


BUILD = dict(head_sha=CANDIDATE, head_branch=session.BRANCH, id=30,
             head_repository={"full_name": session.PROJECT}, actor={"id": 13900396},
             run_attempt=1, path=".github/workflows/prepare-image.yaml", event="push", conclusion="success")


class Session(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_only_read_permissions_and_no_deployment_or_identity_in_new_job(self):
        workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
        w = yaml.safe_load((workflows / "inspect-migration.yaml").read_text())
        self.assertEqual(w["permissions"], {"contents": "read", "actions": "read"})
        self.assertEqual(list(w.get("on", w.get(True))), ["workflow_dispatch"])
        job = w["jobs"]["inspect"]
        self.assertNotIn("environment", job)
        self.assertNotIn("secrets.IMAGE_REVIEW_IDENTITY", str(w))
        self.assertIn("refs/heads/main", job["if"])
        self.assertEqual([step["with"]["path"] for step in job["steps"] if
                          "upload-artifact" in step.get("uses", "")],
                         ["${{ runner.temp }}/recipient.json", "${{ runner.temp }}/inspection.json",
                          "${{ runner.temp }}/handoff.json"])
        publish = yaml.safe_load((workflows / "publish-image.yaml").read_text())["jobs"]
        self.assertIn("scripts.session_proof", str(publish["review"]["steps"]))
        self.assertEqual(publish["publish"]["needs"], "review")
        self.assertEqual(publish["publish"]["environment"]["name"], "production")

    def test_wrong_actor_branch_and_retries_fail_closed(self):
        proof.validate_session(RUN, MAIN, CANDIDATE)
        for field, value in (("actor", {"id": 0}), ("head_branch", "other"), ("run_attempt", 2),
                             ("event", "pull_request"), ("head_sha", CANDIDATE), ("display_title", "wrong")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                proof.validate_session({**RUN, field: value}, MAIN, CANDIDATE)

    def test_invalid_key_generation_fails_before_emitting_any_recipient(self):
        with patch.object(session, "cmd", side_effect=[b"tmpfs", b"invalid"]) as proc, self.assertRaises(ValueError):
            session.begin(self.root / "key")
        self.assertIn("--net", proc.call_args.args)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_changed_candidate_or_failed_inspection_cannot_get_a_box(self):
        with patch.object(session, "preparation", return_value=PREP), \
                patch.object(session, "api", return_value={"object": {"sha": CANDIDATE}}), \
                patch.object(session, "cmd", side_effect=[b"", CANDIDATE.encode(), MAIN.encode(),
                             b"different"]), \
                patch.object(session, "archives") as archives, self.assertRaises(ValueError):
            session.finish(self.root, MAIN, CANDIDATE, b"", b"")
        archives.assert_not_called()

    def test_gate_requires_exact_run_files_and_report(self):
        stats = {a: {"manifest": "sha256:" + digest(a.encode())} for a in ("amd64", "arm64")}
        (self.root / "run.json").write_text(json.dumps(BUILD))
        raw = json.dumps({"commit": CANDIDATE, "run": PREP, "version": scan.VERSION,
                          "images": {a: {"image": v["manifest"]} for a, v in stats.items()}}).encode()
        target = self.root / "approved/distribution"
        target.mkdir(parents=True)
        (target / "review.json").write_bytes(raw)
        files = [{"expired": False, "name": name, "id": i, "digest": "sha256:" + digest(name.encode()),
                  "workflow_run": {"id": int(PREP), "head_sha": CANDIDATE}}
                 for i, name in enumerate(("distribution", "review-amd64", "review-arm64"), 1)]
        metadata = dict(total_count=3, artifacts=files)
        (self.root / "artifacts.json").write_text(json.dumps(metadata))
        fingerprint = digest(json.dumps(proof.approved_files(metadata, PREP, CANDIDATE), sort_keys=True).encode())
        receipt = dict(session=SESSION, main=MAIN, candidate=CANDIDATE, preparation=PREP, review=digest(raw),
                       stats=stats, artifacts=fingerprint, pin=proof.PIN,
                       envelope_sha256="e"*64)
        with patch.object(proof, "session_for", return_value=RUN), patch.object(proof, "candidate_diff"), \
                patch.object(proof, "document", return_value=receipt) as document:
            session_id, stamp = proof.gate(MAIN, CANDIDATE, PREP, self.root)
            self.assertEqual(session_id, SESSION)
            self.assertEqual(proof.gate(MAIN, CANDIDATE, PREP, self.root, stamp), (SESSION, stamp))
            with self.assertRaises(ValueError):
                proof.gate(MAIN, CANDIDATE, PREP, self.root, "changed")
            document.return_value = {**receipt, "envelope_sha256": "b"*64}
            with self.assertRaises(ValueError):
                proof.gate(MAIN, CANDIDATE, PREP, self.root, stamp)
            for key in receipt:
                document.return_value = {**receipt, key: ""}
                with self.subTest(key=key), self.assertRaises(ValueError):
                    proof.gate(MAIN, CANDIDATE, PREP, self.root)

    def test_reject_modified_inspection_zip(self):
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as archive:
            archive.writestr("inspection.json", '{"ok":true}')
        data = raw.getvalue()
        artifact = dict(name="inspection", id=1, expired=False, size_in_bytes=len(data),
                        workflow_run={"id": 40, "head_sha": MAIN},
                        digest="sha256:" + digest(data))
        with patch.object(proof, "api", return_value={"artifacts": [artifact]}), \
                patch.object(proof, "cmd", return_value=data) as read:
            self.assertEqual(proof.document(SESSION, MAIN, "inspection"), {"ok": True})
            read.return_value += b"extra"
            with self.assertRaises(ValueError):
                proof.document(SESSION, MAIN, "inspection")

    def test_changed_sources_rejected_before_use(self):
        (self.root / "sources.tar").write_bytes(b"changed")
        review = dict(version=scan.VERSION, commit=CANDIDATE, sealed=True, sources_sha256=digest(b"ok"))
        with self.assertRaises(ValueError):
            scan.inspect(self.root, review, CANDIDATE)

    def test_layer_corruption_fails_before_parsing(self):
        class OCI:
            def extractfile(self, unused):
                return io.BytesIO(b"wrong")
        with self.assertRaises(ValueError):
            scan.filesystem(OCI(), [{"digest": "sha256:" + digest(b"ok")}])

    def test_only_exact_candidate_push_can_consume_recipient(self):
        binding = dict(session=SESSION, main=MAIN, candidate=CANDIDATE, pin=proof.PIN, recipient="age1"+"a"*58)
        with patch.object(proof, "session_for", return_value={**RUN, "status": "in_progress"}) as find, \
                patch.object(proof, "candidate_diff"), patch.object(proof, "document", return_value=binding) as doc:
            self.assertEqual(proof.recipient(MAIN, CANDIDATE, BUILD), binding["recipient"])
            for field, value in (("actor", {"id": 0}), ("head_branch", "main"), ("run_attempt", 2),
                                 ("head_sha", MAIN), ("event", "workflow_dispatch"), ("event", "schedule"),
                                 ("path", ".github/workflows/auto-update.yaml")):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    proof.recipient(MAIN, CANDIDATE, {**BUILD, field: value})
            for field in binding:
                doc.return_value = {**binding, field: "foreign"}
                with self.subTest(field=field), self.assertRaises(ValueError):
                    proof.recipient(MAIN, CANDIDATE, BUILD)
            doc.return_value = binding
            find.return_value = RUN
            with self.assertRaises(ValueError):
                proof.recipient(MAIN, CANDIDATE, BUILD)

    def test_no_second_inspection_or_moved_branch(self):
        for main, candidate, runs in [(MAIN, CANDIDATE, [RUN, RUN]), (MAIN, CANDIDATE, []),
                                      (CANDIDATE, CANDIDATE, [RUN]), (MAIN, MAIN, [RUN])]:
            responses = [{"object": {"sha": main}}, {"object": {"sha": candidate}},
                         {"total_count": len(runs), "workflow_runs": runs}]
            with patch.object(proof, "api", side_effect=responses), self.assertRaises(ValueError):
                proof.session_for(MAIN, CANDIDATE)

    def test_no_secret_fallback_or_other_workflow_route(self):
        workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
        secret = "secrets.MIGRATION_14320_2_IDENTITY"
        for path in workflows.glob("*.yaml"):
            text = path.read_text()
            self.assertEqual(text.count(secret), int(path.name == "publish-image.yaml"))
            if path.name == "auto-update.yaml":
                self.assertNotIn("migration_recipient", text)
                self.assertNotIn("session_proof", text)
        jobs = yaml.safe_load((workflows / "publish-image.yaml").read_text())["jobs"]
        steps = jobs["publish"]["steps"]
        bound, = [s for s in steps if secret in str(s)]
        self.assertEqual(bound["if"], "needs.review.outputs.version == '1.4.320-2' && steps.recheck.outputs.verified == 'true'")
        self.assertEqual(bound["env"]["IDENTITY"], "${{ secrets.MIGRATION_14320_2_IDENTITY }}")
        ordinary, = [s for s in steps if "secrets.IMAGE_REVIEW_IDENTITY" in str(s)]
        self.assertEqual(ordinary["if"], "needs.review.outputs.version != '1.4.320-2'")
        recheck, = [s for s in steps if s.get("id") == "recheck"]
        self.assertIn("session_proof recheck", recheck["run"])
        self.assertLess(steps.index(recheck), steps.index(bound))
        self.assertIn("needs.review.outputs.inspection", recheck["env"]["INSPECTION"])
        prep = yaml.safe_load((workflows / "prepare-image.yaml").read_text())["jobs"]
        self.assertEqual(prep["migration"]["steps"][0]["with"]["ref"], "main")
        self.assertEqual(prep["migration"]["if"], "github.ref == 'refs/heads/" + session.BRANCH + "'")
        self.assertIn("needs.migration.outputs.recipient != ''", prep["verify"]["if"])

    def test_exact_migration_diff_and_parent(self):
        with patch.object(session, "DIFF", digest(b"reviewed")):
            for parent, delta in ((MAIN, b"reviewed"), (MAIN, b"altered"), (CANDIDATE, b"reviewed")):
                with patch.object(session, "cmd", side_effect=[parent.encode(), delta]):
                    if parent == MAIN and delta == b"reviewed":
                        session.candidate_diff(MAIN, CANDIDATE)
                    else:
                        with self.assertRaises(ValueError):
                            session.candidate_diff(MAIN, CANDIDATE)
