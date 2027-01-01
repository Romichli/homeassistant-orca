"""Offline checks for source integrity, OCI identity and manual review gates."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import collect_sources as sources, image_inventory, review_artifacts, review_oci


ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Sources(unittest.TestCase):
    def test_exact_source_versions_and_distinct_historical_revisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            tsv = Path(tmp) / "inventory"
            tsv.write_text("a\t3+b1\tsrc\t3\nb\t3+b2\tsrc\t3\na\t2\tsrc\t2\n")
            self.assertEqual(sources.packages(tsv), {("src", "2"), ("src", "3")})
            with patch.object(sources, "index", return_value=[]):
                with self.assertRaisesRegex(ValueError, "unavailable"):
                    sources.resolve(sources.packages(tsv), None, None)
            tsv.write_text("")
            with self.assertRaises(ValueError):
                sources.packages(tsv)

    def test_reject_unsafe_or_duplicate_filenames(self):
        for name in ("../a", "/etc/fake", "a/b", "..", "a?b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                sources.file_table(f" {digest(b'x')} 1 {name}\n")
        with self.assertRaises(ValueError):
            sources.file_table(f" {digest(b'x')} 1 src.tar\n" * 2)

    def test_bad_download_never_counts_as_verified(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run"):
            file = Path(tmp) / "source"
            file.write_bytes(b"good")
            for sha, size in ((digest(b"evil"), 4), (digest(b"good"), 1)):
                with self.assertRaises(ValueError):
                    sources.fetch("https://example.invalid", file, sha, size)

    def test_partial_integrity_expectations_fail_before_request(self):
        with patch.object(subprocess, "run") as curl:
            for sha, size in ((digest(b"good"), None), (None, 4)):
                with self.subTest(sha=sha, size=size), self.assertRaisesRegex(ValueError, "both"):
                    sources.fetch("https://example.invalid", Path("unused"), sha, size)
            curl.assert_not_called()

    def test_retry_after_honors_seconds_and_dates_with_a_finite_wait(self):
        for header, delay in ((b"10", 10), (b"Thu, 01 Jan 1970 00:00:15 GMT", 15), (b"bad", 1)):
            failure = subprocess.CalledProcessError(22, "curl", output=header)
            with self.subTest(header=header), patch("time.sleep") as sleep, patch("time.time", return_value=0), \
                    patch.object(subprocess, "run", side_effect=[failure, None]) as curl:
                sources.fetch("https://example.invalid", Path("unused"))
                self.assertIn("%header{retry-after}", curl.call_args.args[0])
                sleep.assert_called_once_with(delay)
        failure = subprocess.CalledProcessError(22, "curl", output=b"9999")
        with patch("time.sleep") as sleep, patch.object(subprocess, "run", side_effect=failure) as curl:
            with self.assertRaises(subprocess.CalledProcessError):
                sources.fetch("https://example.invalid", Path("unused"))
            sleep.assert_not_called()
            curl.assert_called_once()

    def test_disk_limit_applies_to_the_complete_file_even_on_resume(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        curl = root / "curl"
        # Simulate curl accepting too much data without an accurate Content-Length.
        curl.write_text("""#!/bin/bash
if [[ $PARTIAL == yes && ! -e ${!#} ]]; then printf go > "${!#}"; exit 18; fi
if [[ $* == *--continue-at* ]]; then printf 'od!!' >> "${!#}"; else printf 'good!!' > "${!#}"; fi
""")
        curl.chmod(0o755)
        for partial in ("yes", "no"):
            path = root / partial
            with patch.dict(os.environ, PATH=f"{root}:/usr/bin:/bin", PARTIAL=partial), patch("time.sleep"):
                with self.assertRaises(subprocess.CalledProcessError):
                    sources.fetch("https://example.invalid", path, digest(b"good"), 4)
                self.assertEqual(path.read_bytes(), b"good")

    def test_slow_download_resumes_then_hashes_the_entire_file(self):
        # Reproduce the curl 28 offset in run 52984266388 using a sparse file.
        received, size = 110086228, 138775676
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "large.tar"
        with path.open("wb") as stream:
            stream.truncate(size)
        expected = sources.sha256(path)
        path.unlink()

        def transfer(command, check, stdout=None):
            self.assertTrue(check)
            self.assertIn("--speed-time", command)
            self.assertIn("--speed-limit", command)
            if not path.exists():
                self.assertLess(int(command[command.index("--max-time") + 1]), 300)
                with path.open("wb") as stream:
                    stream.truncate(received)
                raise subprocess.CalledProcessError(28, command)
            self.assertEqual(command[command.index("--continue-at") + 1], "-")
            self.assertEqual(path.stat().st_size, received)
            with path.open("ab") as stream:
                stream.truncate(size)

        with patch.object(subprocess, "run", side_effect=transfer), patch("time.sleep"):
            sources.fetch("https://example.invalid", path, expected, size)
            path.unlink()
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                sources.fetch("https://example.invalid", path, "0"*64, size)

    def test_range_refusal_restarts_and_unpinned_downloads_never_resume(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "file"

        def transfer(command, check, stdout=None):
            if not path.exists():
                path.write_bytes(b"bad")
                raise subprocess.CalledProcessError(18, command)
            if "--continue-at" in command:
                raise subprocess.CalledProcessError(33, command)
            path.write_bytes(b"good")

        for args, count in (((digest(b"good"), 4), 3), ((), 2)):
            with patch.object(subprocess, "run", side_effect=transfer) as curl, patch("time.sleep"):
                sources.fetch("https://example.invalid", path, *args)
                self.assertEqual(curl.call_count, count)
                self.assertEqual(path.read_bytes(), b"good")
                path.unlink()

    def test_repeated_stalls_exhaust_a_finite_budget(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "file"
        with patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(28, "curl")) as curl, \
                patch("time.sleep"), self.assertRaises(subprocess.CalledProcessError):
            sources.fetch("https://example.invalid", path, digest(b"x"), 1)
        attempts = [call.args[0] for call in curl.call_args_list]
        self.assertGreater(len(attempts), 1)
        self.assertLess(sum(int(cmd[cmd.index("--max-time") + 1]) for cmd in attempts), 5 * 300)

    def test_worker_failure_blocks_descriptors_and_conflicting_sources_never_download(self):
        files = {"example.tar": {"size": 20, "sha256": "a"*64},
                 "example.dsc": {"size": 10, "sha256": "b"*64}}
        record = dict(url="https://example.invalid", files=files)
        with patch.object(sources, "fetch", side_effect=ValueError("failed transfer")) as fetch:
            with self.assertRaisesRegex(ValueError, "failed transfer"):
                sources.collect([record], Path("."))
            fetch.reset_mock()
            other = dict(record, files={"example.tar": {"size": 20, "sha256": "c"*64}})
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                sources.collect([record, other], Path("."))
            fetch.assert_not_called()

    def test_descriptor_must_match_every_archived_file(self):
        tar = b"data"
        desc = f"Source: test\nVersion: 1\nChecksums-Sha256:\n {digest(tar)} 4 src.tar\n".encode()
        files = {"src.dsc": desc, "src.tar": tar}
        record = dict(package="test", version="1", url="https://example.invalid",
                      files={k: dict(size=len(v), sha256=digest(v)) for k, v in files.items()})
        with tempfile.TemporaryDirectory() as tmp, patch.object(sources, "fetch") as fetch:
            fetch.side_effect = lambda url, path, sha, size: path.write_bytes(files[path.name])
            sources.collect([record], Path(tmp))
            header = b"-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA256\n\n"
            signature = (b"\n-----BEGIN PGP SIGNATURE-----\nVersion: GnuPG v1\n\n"
                         b"fixture\n-----END PGP SIGNATURE-----\n")
            files["src.dsc"] = header + desc + signature
            sources.collect([record], Path(tmp))
            for bad in (desc + b"Version: 1\n", desc + b"Source: test\n",
                        desc.replace(b"Version: 1\n", b""), desc.replace(digest(tar).encode(), b"a" * 64)):
                files["src.dsc"] = header + bad + signature
                with self.assertRaises(ValueError):
                    sources.collect([record], Path(tmp))
            files["src.dsc"] = header + desc
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                sources.collect([record], Path(tmp))
            files["src.dsc"] = header + desc + signature
            record["version"] = "2"
            with self.assertRaisesRegex(ValueError, "descriptor"):
                sources.collect([record], Path(tmp))


class BundledJavaScript(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.paths = [root / "corepack", root / "yarn"]
        pins = {}
        for path in self.paths:
            path.mkdir()
            files = {"package.json": json.dumps(dict(name=path.name, version="1.0.0")),
                     "lib/cli.js": "reviewed code", "LICENSE": "reviewed license"}
            for name, text in files.items():
                (path / name).parent.mkdir(exist_ok=True)
                (path / name).write_text(text)
            hashes = {name: digest(text.encode()) for name, text in files.items()}
            pins[path.name] = ("1.0.0", digest(json.dumps(hashes, sort_keys=True).encode()))
        self.enterContext(patch.object(image_inventory, "REVIEWED_BUNDLES", pins))
        self.enterContext(patch.object(image_inventory, "DOC", ROOT / "orca_ade/licenses"))

    def test_records_the_verified_files_for_each_platform_inventory(self):
        evidence = image_inventory.verify_bundles(*self.paths)
        for name in ("corepack", "yarn"):
            self.assertEqual(evidence[name]["files"]["lib/cli.js"], digest(b"reviewed code"))

    def test_same_version_drift_and_new_files_require_review(self):
        for path in self.paths:
            for name in ("lib/cli.js", "lib/extra.js", "LICENSE", "package.json"):
                with self.subTest(tool=path.name, file=name):
                    target = path / name
                    original = target.read_bytes() if target.exists() else None
                    target.write_text('{"name":"changed","version":"2.0.0"}')
                    with self.assertRaisesRegex(ValueError, "Unreviewed"):
                        image_inventory.verify_bundles(*self.paths)
                    if original is None:
                        target.unlink()
                    else:
                        target.write_bytes(original)

    def test_missing_or_redirected_bundle_file_fails(self):
        target = self.paths[1] / "lib/cli.js"
        target.unlink()
        with patch.object(image_inventory, "bundle_paths", return_value=self.paths):
            with self.assertRaisesRegex(ValueError, "Unreviewed yarn"):
                image_inventory.inventory()
        target.symlink_to(self.paths[0] / "lib/cli.js")
        with self.assertRaisesRegex(ValueError, "symlink"):
            image_inventory.verify_bundles(*self.paths)

    def test_reviewed_notices_must_match_the_build_context(self):
        source = ROOT / "orca_ade/licenses"
        image_inventory.verify_notices(source)
        with tempfile.TemporaryDirectory() as tmp:
            for name in image_inventory.REVIEWED_NOTICES:
                target = Path(tmp) / name
                with self.assertRaises(ValueError):
                    image_inventory.verify_notices(Path(tmp))
                target.write_text("changed")
                with self.assertRaisesRegex(ValueError, "license notice"):
                    image_inventory.verify_notices(Path(tmp))
                target.write_bytes((source / name).read_bytes())


class Inventory(unittest.TestCase):
    def test_sbom_must_cover_the_debian_and_js_inventories(self):
        packages = {"debian": ["example:arm64\t2\texample\t2"], "node": "v24.0.0",
                    "javascript": [{"name": "demo", "version": "1.0.0"}]}
        with self.assertRaises(ValueError) as failure:
            review_oci.check_coverage(packages, {"packages": []})
        for missing in ("demo", "example", "github.com/spf13/cobra", "golang.org/x/term", "stdlib"):
            self.assertIn(missing, str(failure.exception))

    def test_image_selection_checks_subject_and_loaded_config(self):
        blobs = {}

        def blob(data):
            payload = json.dumps(data).encode()
            key = digest(payload)
            blobs["blobs/sha256/" + key] = payload
            return {"digest": "sha256:" + key, "size": len(payload)}

        class Archive:
            def extractfile(self, name):
                return io.BytesIO(blobs[name])

        config = blob({"architecture": "amd64"})
        image = blob({"config": config, "layers": []})
        image["platform"] = {"os": "linux", "architecture": "amd64"}
        for subject in (image["digest"][7:], "0"*64):
            statement = blob({"subject": [{"digest": {"sha256": subject}}],
                              "predicate": {"packages": [{"name": "fixture"}]}})
            statement["annotations"] = {"in-toto.io/predicate-type": "https://spdx.dev/Document"}
            attestation = blob({"layers": [statement]})
            attestation["platform"] = {"os": "unknown", "architecture": "unknown"}
            attestation["annotations"] = {"vnd.docker.reference.type": "attestation-manifest",
                                          "vnd.docker.reference.digest": image["digest"]}
            root = blob({"manifests": [image, attestation]})
            blobs["index.json"] = json.dumps({"manifests": [root]}).encode()
            with self.assertRaisesRegex(ValueError, "Docker config"):
                review_oci.select_image(Archive(), "amd64", "sha256:" + "0"*64)
            if subject == image["digest"][7:]:
                result = review_oci.select_image(Archive(), "amd64", config["digest"])
                self.assertEqual(result[:2], (root["digest"], image["digest"]))
            else:
                with self.assertRaisesRegex(ValueError, "Unbound"):
                    review_oci.select_image(Archive(), "amd64", config["digest"])

    def test_unreviewed_npm_packages_stop_preparation(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            meta = folder / "package.json"
            meta.write_text('{"name":"@npmcli/agent","version":"4.0.2","license":"ISC"}')
            with patch.object(image_inventory, "DOC", ROOT / "orca_ade/licenses"):
                index = (image_inventory.DOC / "README.md").read_text()
                self.assertIn("npm-agent-ISC", str(image_inventory.js_package(folder, index)))
                meta.write_text(meta.read_text().replace("4.0.2", "4.0.3"))
                with self.assertRaisesRegex(ValueError, "missing notice"):
                    image_inventory.js_package(folder, index)

    def test_layer_records_include_removed_or_upgraded_packages(self):
        blobs, layers = {}, []
        for version in ("1", "2"):
            data = (f"Package: libexample\nStatus: install ok installed\n"
                    f"Source: example ({version})\nVersion: {version}+b1\n").encode()
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as layer:
                entry = tarfile.TarInfo("./var/lib/dpkg/status")
                entry.size = len(data)
                layer.addfile(entry, io.BytesIO(data))
            key = digest(buf.getvalue())
            blobs["blobs/sha256/" + key] = buf.getvalue()
            layers.append({"digest": "sha256:" + key})
        class Archive:
            def extractfile(self, name):
                return io.BytesIO(blobs[name])
        self.assertEqual(review_oci.layer_packages(Archive(), layers),
                         {"libexample\t1+b1\texample\t1", "libexample\t2+b1\texample\t2"})


class ReviewArtifacts(unittest.TestCase):
    def test_only_the_approved_artifacts_can_supply_sealed_files(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        commit = "a"*40
        review = dict(run="42", sealed=True, commit=commit, images={
            arch: dict(arch=arch, commit=commit, image="sha256:" + digest(arch.encode()))
            for arch in ("amd64", "arm64")})
        archives, artifacts = {}, []
        for number, name in enumerate(("distribution", "review-amd64", "review-arm64"), 1):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as archive:
                if name == "distribution":
                    archive.writestr("review.json", json.dumps(review))
                    archive.writestr("sources.tar.age", b"sealed")
                else:
                    archive.writestr("candidate.tar.age", name)
            archives[number] = buf.getvalue()
            artifacts.append(dict(id=number, name=name, digest="sha256:" + digest(archives[number]),
                                  workflow_run=dict(id=42, head_sha=commit), expired=False))

        def gh(command, stdout, check):
            stdout.write(archives[int(command[-1].split("/")[-2])])

        def run(folder, **extra):
            work = root / folder
            work.mkdir()
            (work / "run.json").write_text(json.dumps(dict(head_sha=commit)))
            (work / "artifacts.json").write_text(json.dumps(dict(total_count=3, artifacts=artifacts)))
            env = dict(REVIEW_RUN="42", RUNNER_TEMP=str(work), GITHUB_REPOSITORY="test/repo",
                       GITHUB_OUTPUT=str(root / "output"), **extra)
            with patch.dict(os.environ, env, clear=True):
                review_artifacts.main()
            return work / "approved"

        with patch.object(subprocess, "run", side_effect=gh) as fetch:
            initial = run("before")
            self.assertEqual(fetch.call_count, 1)
            self.assertFalse(list(initial.rglob("*.age")))
            fingerprint = (root / "output").read_text().strip().split("=")[1]
            with self.assertRaisesRegex(ValueError, "changed"):
                run("changed", EXPECTED_CANDIDATE=commit, EXPECTED_ARTIFACTS="0"*64)
            self.assertEqual(fetch.call_count, 1)
            approved = dict(EXPECTED_CANDIDATE=commit, EXPECTED_ARTIFACTS=fingerprint)
            after = run("after", **approved)
            self.assertEqual(len(list(after.rglob("*.age"))), 3)
            for number in archives:
                original = archives[number]
                archives[number] += b"changed"
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    run(f"bad-{number}", **approved)
                archives[number] = original


class Promotion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "approved/distribution/review.json"
        self.path.parent.mkdir(parents=True)
        for tool, code in {
            "git": 'echo "$TAG_SHA"',
            "curl": '[[ -z ${IDENTITY+x} && -z ${GH_TOKEN+x} ]] || exit 63\nprintf sources > "${!#}"',
            "age": 'cat "${!#}" > "$5"',
            "skopeo": 'printf index',
        }.items():
            script = self.root / tool
            script.write_text("#!/bin/bash\n" + code + "\n")
            script.chmod(0o755)
        version = subprocess.check_output(["python3", "scripts/update_upstream.py", "--app-version"],
                                          text=True, cwd=ROOT).strip()
        self.env = dict(PATH=f"{self.root}:/usr/bin:/bin", RUNNER_TEMP=tmp.name, GITHUB_REF_TYPE="branch",
                        REVIEW_RUN="1", GITHUB_SHA="a"*40, TAG_SHA="a"*40, GITHUB_REPOSITORY="test/repo",
                        GITHUB_SERVER_URL="https://example.invalid", IDENTITY="fixture", GH_TOKEN="fixture")
        (self.root / f"orca-sources-{version}.tar").write_bytes(b"sources")
        self.review = dict(commit=self.env["GITHUB_SHA"], run="1", sealed=True, version=version,
                           sources_sha256=digest(b"sources"), images={})
        for arch in ("amd64", "arm64"):
            archive = self.root / "approved" / ("review-" + arch) / "candidate.tar.age"
            archive.parent.mkdir()
            archive.write_bytes(arch.encode())
            (self.root / (arch + ".tar")).write_bytes(arch.encode())
            self.review["images"][arch] = dict(archive_sha256=digest(arch.encode()),
                                               index="sha256:" + digest(b"index"))

    def verify(self, approval=None):
        self.path.write_text(json.dumps(self.review))
        self.env["APPROVED"] = approval or digest(self.path.read_bytes())
        return subprocess.run(["bash", "scripts/verify_distribution.sh"], env=self.env, cwd=ROOT,
                              capture_output=True, timeout=10).returncode

    def test_matching_archive_and_public_source(self):
        self.assertEqual(self.verify(), 0)
        self.assertEqual((self.root / "sources.tar").read_bytes(), b"sources")

    def test_wrong_approval_tag_and_unsealed_run_fail_before_download(self):
        self.assertNotEqual(self.verify("0"*64), 0)
        self.env["TAG_SHA"] = "b"*40
        self.assertNotEqual(self.verify(), 0)
        self.env["TAG_SHA"] = self.env["GITHUB_SHA"]
        self.review["sealed"] = False
        self.assertNotEqual(self.verify(), 0)
        self.assertFalse((self.root / "sources.tar").exists())

    def test_corrupted_public_sources_and_image_archives(self):
        self.review["sources_sha256"] = digest(b"replacement")
        self.assertNotEqual(self.verify(), 0)
        self.assertEqual((self.root / "amd64.tar").read_bytes(), b"amd64")
        self.review["sources_sha256"] = digest(b"sources")
        self.review["images"]["arm64"]["archive_sha256"] = "0"*64
        self.assertNotEqual(self.verify(), 0)
