"""Release policy checks against disposable copies of the repository files."""
from contextlib import ExitStack, redirect_stdout
from io import BytesIO, StringIO
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import update_upstream as updater


class Update(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.files = []
        for attr in ("DOCKERFILE", "CONFIG", "CHECKSUMS", "VERSIONS", "CHANGELOG", "TARGET"):
            original = getattr(updater, attr)
            path = Path(tmp.name) / original.name
            shutil.copyfile(original, path)
            if attr != "TARGET":
                self.files.append(path)
            stack.enter_context(patch.object(updater, attr, path))
        self.hashes = {"version": "999.0.0", "x64": "a" * 64, "arm64": "b" * 64,
                "browser": {"amd64": "c" * 64, "arm64": "d" * 64}}
        self.release = {"tag_name": "v999.0.0", "assets": []}
        self.sums = ""
        for arch in ("x64", "arm64"):
            name = f"orca-server-linux-{arch}.tar.gz"
            self.release["assets"].append({"name": name, "digest": "sha256:" + self.hashes[arch]})
            self.sums += f"{self.hashes[arch]}  {name}\n"
        for arch, digest in self.hashes["browser"].items():
            self.release["assets"].append({"name": f"orca-ide_999.0.0_{arch}.deb",
                                           "digest": "sha256:" + digest})
        self.release["assets"].insert(0, {"name": "orca-server-sha256sums.txt",
                                       "digest": "sha256:" + hashlib.sha256(self.sums.encode()).hexdigest()})
        self.get = stack.enter_context(patch.object(updater, "get", side_effect=self.metadata))
        self.download = stack.enter_context(patch("urllib.request.urlopen", side_effect=self.checksum_file))
        self.current, self.app = updater.pins()

    def metadata(self, url):
        self.assertEqual(url, "https://api.github.com/repos/stablyai/orca/releases/tags/v999.0.0")
        return self.release

    def checksum_file(self, url, timeout):
        self.assertEqual(url, "https://github.com/stablyai/orca/releases/download/v999.0.0/orca-server-sha256sums.txt")
        return BytesIO(self.sums.encode())

    def run_update(self, candidate, *args):
        updater.TARGET.write_text(candidate + "\n")
        with patch("sys.argv", ["update", *args]):
            updater.main()

    def test_reject_missing_duplicate_or_tagged_image(self):
        manifest = updater.CONFIG.read_text()
        image = f'image: "{updater.IMAGE}"'
        for invalid in ("", image + "\n" + image, image[:-1] + ':latest"', 'image: "other"'):
            updater.CONFIG.write_text(manifest.replace(image, invalid))
            with self.subTest(invalid=invalid), self.assertRaises(SystemExit):
                updater.pins()

    def test_update_preserves_catalog_image_and_rejects_another_namespace(self):
        self.run_update("v999.0.0", "--apply")
        self.assertIn('image: "ghcr.io/romichli/homeassistant-orca"', updater.CONFIG.read_text())
        updater.CONFIG.write_text(updater.CONFIG.read_text().replace("ghcr.io/romichli/", "ghcr.io/other/"))
        with self.assertRaises(SystemExit):
            updater.pins()

    def test_check_is_read_only(self):
        before = [file.read_bytes() for file in self.files]
        output = StringIO()
        with redirect_stdout(output):
            self.run_update("v999.0.0")
        fields = dict(line.split("=", 1) for line in output.getvalue().splitlines())
        self.assertEqual(json.loads(fields["checksums"]), self.hashes)
        self.assertEqual(before, [file.read_bytes() for file in self.files])

    def test_local_verification_and_unchanged_release_skip_downloads(self):
        self.run_update("v" + self.current, "--verify")
        self.run_update("v" + self.current)
        self.get.assert_not_called()
        self.download.assert_not_called()

    def test_missing_duplicate_or_malformed_local_pins(self):
        good = json.loads(updater.CHECKSUMS.read_text())
        updater.CHECKSUMS.unlink()
        with self.assertRaises(SystemExit):
            updater.pins()
        for bad in ("{}", "invalid", json.dumps({**good, "version": "0.0.1"}),
                    json.dumps({**good, "arm64": None}), json.dumps({**good, "x64": "short"}),
                    '{"arm64":"duplicate",' + json.dumps(good)[1:]):
            updater.CHECKSUMS.write_text(bad)
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                updater.pins()

    def test_bad_release_metadata_or_checksum_list_never_changes_files(self):
        before = [file.read_bytes() for file in self.files]
        original = self.sums
        for bad in ("", original * 2, original.splitlines()[0], original.replace("arm64", "arm64.bak"),
                    original.replace("a" * 64, "e" * 64), original.replace("a" * 64, "abc")):
            self.sums = bad
            self.release["assets"][0]["digest"] = "sha256:" + hashlib.sha256(self.sums.encode()).hexdigest()
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.run_update("v999.0.0", "--apply")
        self.sums = original
        with self.assertRaisesRegex(SystemExit, "checksum file digest"):
            self.run_update("v999.0.0", "--apply")
        self.release["assets"][0]["digest"] = "sha256:" + hashlib.sha256(original.encode()).hexdigest()
        assets = self.release["assets"]
        for bad in (assets[:1], assets * 2, [assets[0], {**assets[1], "digest": None}]):
            self.release["assets"] = bad
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.run_update("v999.0.0", "--apply")
        self.assertEqual(before, [file.read_bytes() for file in self.files])

    def test_changed_hashes_after_smoke_never_reach_the_commit(self):
        before = [file.read_bytes() for file in self.files]
        tested = json.dumps({**self.hashes, "arm64": "c" * 64})
        with self.assertRaisesRegex(SystemExit, "changed after"):
            self.run_update("v999.0.0", "--apply", "--expected-checksums", tested)
        self.assertEqual(before, [file.read_bytes() for file in self.files])

    def test_invalid_or_older_version_cannot_reset_revision(self):
        before = [file.read_bytes() for file in self.files]
        for tag in ("", "v0.0.1", "v" + self.current, "999.0.0", "v999.0.0-rc.1", "v999.0.0\nupdate=true", "v999.00.0"):
            with self.subTest(tag=tag), self.assertRaises(SystemExit):
                self.run_update(tag, "--apply")
        self.get.assert_not_called()
        self.assertEqual(before, [file.read_bytes() for file in self.files])

    def test_target_must_be_a_stable_published_release(self):
        for bad in ({"draft": True}, {"prerelease": True}, {"tag_name": "v999.0.1"}):
            with self.subTest(bad=bad), patch.dict(self.release, bad), self.assertRaises(SystemExit):
                self.run_update("v999.0.0")
        self.download.assert_not_called()

    def test_offline_verification_checks_the_target_before_merge(self):
        for flag, expected in (("--verify", f"version={self.app}\norca={self.current}\n"),
                               ("--app-version", self.app + "\n")):
            for bad in ("v0.0.1", "v999.0.0-beta", "v999.0.0\n", "latest"):
                with self.subTest(flag=flag, bad=bad), self.assertRaises(SystemExit):
                    self.run_update(bad, flag)
            with redirect_stdout(StringIO()) as output:
                self.run_update("v999.0.0", flag)
            self.assertEqual(output.getvalue(), expected)
        self.get.assert_not_called()
        self.download.assert_not_called()

    def test_browser_assets_must_be_unique_and_pinned(self):
        assets = self.release["assets"]
        for invalid in [assets[:-1], assets + assets[-1:],
                        assets[:-1] + [{**assets[-1], "digest": "sha256:wrong"}]]:
            with patch.dict(self.release, assets=invalid), self.assertRaises(SystemExit):
                self.run_update("v999.0.0", "--apply")
        self.assertEqual(updater.pins(), (self.current, self.app))

    def built_pins(self):
        # Exercise the image's checksum assembly for normal and smoke builds.
        docker = updater.DOCKERFILE.read_text().replace('\\\n', "")
        command, = [line[4:] for line in docker.splitlines() if line.startswith("RUN jq ")]
        command = command.replace("/tmp/server-pins.json", "orca-checksums.json")
        command = command.replace("/orca-checksums.json", "runtime.json")
        subprocess.run(["bash", "-ec", command], cwd=updater.CHECKSUMS.parent,
                       env={"ORCA_DEFAULT_VERSION": "999.0.0", "PATH": "/usr/bin:/bin"}, check=True)
        return json.loads((updater.CHECKSUMS.parent / "runtime.json").read_text())

    def test_smoke_build_uses_proposed_browser_pins(self):
        updater.CHECKSUMS.write_text(json.dumps(self.hashes))
        self.assertEqual(self.built_pins(), self.hashes)

    def test_approval_expects_server_only_checksum_file(self):
        self.assertEqual(set(json.loads(updater.CHECKSUMS.read_text())), {"version", "x64", "arm64"})
        docker = updater.DOCKERFILE.read_text()
        for arch in ("amd64", "arm64"):
            updater.DOCKERFILE.write_text(docker.replace("--arg browser_" + arch, "--arg missing"))
            with self.assertRaises(SystemExit):
                updater.pins()

    def test_bump_preserves_agent_pins(self):
        expected = updater.VERSIONS.read_text().replace(
            f"| Orca server | `stablyai/orca` | `{self.current}` |",
            "| Orca server | `stablyai/orca` | `999.0.0` |", 1,
        )
        self.run_update("v999.0.0", "--apply", "--expected-checksums", json.dumps(self.hashes))
        self.assertEqual(json.loads(updater.CHECKSUMS.read_text()),
                         {k: v for k, v in self.hashes.items() if k != "browser"})
        self.assertEqual(self.built_pins(), self.hashes)
        self.assertEqual(updater.pins(), ("999.0.0", "999.0.0-1"))
        self.assertEqual(updater.VERSIONS.read_text(), expected)
        self.assertTrue(updater.CHANGELOG.read_text().startswith("# Changelog\n\n## 999.0.0-1\n"))
        self.assertIn("[Orca 999.0.0](https://github.com/stablyai/orca/releases/tag/v999.0.0)",
                      updater.CHANGELOG.read_text())

    def test_malformed_revision_or_arg_before_from(self):
        config = updater.CONFIG.read_text()
        for bad in (self.current, self.current + "-0", self.current + "-1-extra"):
            updater.CONFIG.write_text(config.replace(self.app, bad))
            with self.assertRaises(SystemExit):
                updater.pins()
        updater.CONFIG.write_text(config)
        updater.DOCKERFILE.write_text(f"ARG ORCA_VERSION={self.current}\nFROM base\n# ARG ORCA_VERSION")
        with self.assertRaises(SystemExit):
            updater.pins()
