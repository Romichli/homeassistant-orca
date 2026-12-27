"""Release privacy checks with synthetic archives only."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import yaml
from scripts import check_release_privacy as guard

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "e" * 40
CONTACTS = {"amd64": guard.digest(b"[]"), "arm64": guard.digest(b"[]")}


def archive(files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return out.getvalue()


def encode(data):
    return json.dumps(data).encode()


def oci(event=False, mail=False, missing=False, wrong=False):
    files = {"oci-layout": b'{"imageLayoutVersion":"1.0.0"}'}

    def add(data):
        raw = encode(data)
        h = guard.digest(raw)
        files["blobs/sha256/" + h] = raw
        return {"digest": "sha256:" + h, "size": len(raw)}

    config = add({"architecture": "amd64", "config": {"Labels": {
        "org.opencontainers.image.source": "https://github.com/Romichli/homeassistant-orca",
        "org.opencontainers.image.revision": COMMIT,
        "other": "test@example.invalid" if mail else "public"}}})
    native = add({"config": config, "layers": []})
    native["platform"] = {"architecture": "amd64", "os": "linux"}
    evidence = []
    provenance = {"buildDefinition": {"buildType": "buildkit"}, "runDetails": {"builder": {"id": "test"}}}
    if event:
        provenance["buildDefinition"]["internalParameters"] = {"github_event_payload": {"id": "synthetic"}}
    for kind, body in (("https://spdx.dev/Document", {"packages": [{"name": "sample"}]}),
                       ("https://slsa.dev/provenance/v1", provenance)):
        if missing and "slsa" in kind:
            continue
        subject = {"digest": {"sha256": "0"*64 if wrong else native["digest"][7:]}}
        layer = add({"predicateType": kind, "subject": [subject], "predicate": body})
        layer["annotations"] = {"in-toto.io/predicate-type": kind}
        layer["mediaType"] = "application/vnd.in-toto+json"
        evidence.append(layer)
    att = add({"config": add({}), "layers": evidence})
    att["annotations"] = {"vnd.docker.reference.digest": native["digest"]}
    att["platform"] = {"architecture": "unknown"}
    files["index.json"] = encode({"manifests": [add({"manifests": [native, att]})]})
    return archive(files)


def source_files(material):
    record = {"package": "pkg", "version": "1", "files": {
        "pkg.tar.gz": {"size": 3, "sha256": guard.digest(b"pkg")}}}
    files = {"build-materials.tar": material, "debian/sources.json": encode([record]),
             "debian/pkg.tar.gz": b"pkg"}
    for suite in guard.collect_sources.SUITES:
        files["debian/" + suite + ".InRelease"] = b"signed fixture"
    for arch in CONTACTS:
        prefix = "review-" + arch + "/"
        files[prefix + "debian.tsv"] = b"pkg\t1\tpkg\t1\n"
        files[prefix + "sbom.spdx.json"] = encode({"packages": [{"name": "sample"}]})
        for item in ("inventory", "image"):
            files[prefix + item + ".json"] = b"{}"
    return files


class Privacy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fixture.tar"
        contacts = patch.object(guard, "CONTACTS", CONTACTS)
        contacts.start()
        self.addCleanup(contacts.stop)

    def test_tar_owner_paths_and_extended_headers_are_checked(self):
        for attr in ("name", "uname", "gname", "pax_headers"):
            out = io.BytesIO()
            with tarfile.open(fileobj=out, mode="w") as tar:
                info = tarfile.TarInfo("safe")
                value = "test@example.invalid"
                setattr(info, attr, {"comment": value} if attr == "pax_headers" else value)
                tar.addfile(info)
            out.seek(0)
            with self.subTest(attr=attr), tarfile.open(fileobj=out) as tar, self.assertRaises(ValueError):
                guard.members(tar)

    def test_require_provenance_and_sbom_bound_to_native_manifest(self):
        self.path.write_bytes(oci())
        guard.image(self.path, "amd64", COMMIT)
        for option in ("event", "mail", "missing", "wrong"):
            self.path.write_bytes(oci(**{option: True}))
            with self.subTest(option=option), self.assertRaises(ValueError):
                guard.image(self.path, "amd64", COMMIT)

    def test_source_scan_rejects_embedded_metadata_unexpected_files_and_bad_packages(self):
        material = archive({"scripts/build.sh": b"echo ready"})
        files = source_files(material)
        with patch.object(guard.subprocess, "check_output", return_value=material):
            self.path.write_bytes(archive(files))
            guard.sources(self.path, COMMIT, revalidate=False)
            for name, content in (("debian/pkg.tar.gz", b"bad"),
                                  ("review-arm64/image.json", b'{"author":"test%40example.invalid"}'),
                                  ("review-amd64/inventory.json", b'{"github_event_payload":{}}'),
                                  ("unexpected", b"extra")):
                self.path.write_bytes(archive({**files, name: content}))
                with self.subTest(name=name), self.assertRaises(ValueError):
                    guard.sources(self.path, COMMIT, revalidate=False)

    def test_sensitive_build_files_are_rejected_even_when_committed(self):
        for name in ("scripts/unsafe", "orca_ade/icon.png", "../path"):
            material = archive({name: b"test@example.invalid"})
            with patch.object(guard.subprocess, "check_output", return_value=material), self.assertRaises(ValueError):
                guard.materials(material, COMMIT)

    def test_json_escapes_duplicates_and_changed_attributions(self):
        with self.assertRaises(ValueError):
            guard.scan(guard.parse(br'{"x":"test\u0040example.invalid"}'))
        with self.assertRaises(ValueError):
            guard.parse(b'{"x":true,"x":false}')
        with self.assertRaises(ValueError):
            guard.spdx({"packages": [{"name": "sample", "supplier": "test@example.invalid"}]}, "arm64")

    def test_reject_synthetic_claims_and_credentials(self):
        for value in ("github_" + "triggering_actor", "github_" + "event_payload",
                      "gh" + "s_" + "x" * 36, "Bearer " + "x" * 40,
                      "fixture" + "%2540" + "example.invalid", "AGE-SECRET-" + "KEY-1" + "A" * 50):
            with self.assertRaises(ValueError):
                guard.scan({"metadata": value})

    def test_cli_does_not_echo_private_input(self):
        self.path.write_text("test@example.invalid")
        result = subprocess.run([sys.executable, "-m", "scripts.check_release_privacy",
                                 "notes", str(self.path)], cwd=ROOT, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"example.invalid", result.stdout + result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_pr_inspects_the_release_export_without_uploading_it(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/build.yaml").read_text())["jobs"]
        steps = jobs["build"]["steps"]
        stage, = [s for s in steps if s.get("id") == "pr"]
        self.assertIn("inspect=true", stage["run"])
        inspect, = [s for s in steps if "prepare_image.sh" in s.get("run", "")]
        self.assertIn("steps.pr.outputs.inspect == 'true'", inspect["if"])
        for step in steps:
            if "upload-artifact" in step.get("uses", "") or "seal_review" in step.get("run", ""):
                self.assertEqual(step["if"], "inputs.prepare_image")
        self.assertEqual(jobs["sources"]["if"], "inputs.prepare_image")

    def test_every_builder_omits_raw_event_and_keeps_attestations(self):
        found = 0
        for path in (ROOT / ".github/workflows").glob("*.yaml"):
            for job in yaml.safe_load(path.read_text())["jobs"].values():
                for step in job.get("steps", []):
                    if step.get("uses", "").startswith("docker/setup-buildx-action@"):
                        self.assertEqual(step["with"]["driver-opts"], "provenance-add-gha=false")
                        found += 1
        self.assertEqual(found, 4)
        image = (ROOT / "scripts/prepare_image.sh").read_text()
        self.assertIn("--sbom=true --provenance=mode=min", image)
        self.assertIn("check_release_privacy image", image)
        self.assertIn("check_release_privacy report", image)
        source = (ROOT / "scripts/prepare_sources.sh").read_text()
        self.assertLess(source.index("check_release_privacy sources"), source.index("seal_review.sh"))
