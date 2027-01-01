"""Offline behavior checks. All writes are confined to temporary directories."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
import unittest

import yaml

APP = Path(__file__).resolve().parents[1] / "orca_ade"


def copy_backup(source, destination, *, legacy=False, repository="local"):
    """Apply Supervisor's full-path filter to temporary copies of both mounts."""
    manifest = yaml.safe_load((APP / "config.yaml").read_text())
    slug = f"{repository}_{manifest['slug']}"
    supervisor = PurePosixPath("/data")
    origins = {
        "data": supervisor / ("addons/data" if legacy else "apps/data") / slug,
        "config": supervisor / ("addon_configs" if legacy else "app_configs") / slug,
    }

    def exclude(folder, names):
        relative = Path(folder).relative_to(source)
        directory = origins[relative.parts[0]].joinpath(*relative.parts[1:])
        return [name for name in names
                if any((directory / name).match(p) for p in manifest["backup_exclude"])]

    for folder in ("data", "config"):
        shutil.copytree(source / folder, destination / folder, symlinks=True, ignore=exclude)


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = {"HOME": tmp.name, "PATH": f"{self.bin}:/usr/bin:/bin", "LANG": "C.UTF-8"}

    def command(self, *args, success=True):
        result = subprocess.run(args, cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=15)
        self.assertEqual(result.returncode == 0, success, result.stdout)
        return result.stdout.strip()

    def executable(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o755)

    def server_bundle(self, directory, version, body):
        # The fake Node runs only our script, never the serve CLI.
        slot = directory / "orcad"
        (slot / "out").mkdir(parents=True, exist_ok=True)
        (slot / "out/package.json").write_text(json.dumps({"version": version}))
        (slot / ".version").write_text("0.1.0+123456789abc")
        self.executable(slot / "orcad.js", """
if [[ "$*" == "--help" ]]; then echo --refuse-public; exit 0; fi
[[ "$PWD" == "${0%/*}" && "$ORCA_VERSION" == 0.1.0+123456789abc ]]
[[ "$ORCA_SERVE_SUPERVISED" == 0 && -z "${ORCA_SERVE_SUPERVISOR_IPC+x}" ]]
[[ "$ORCA_USER_DATA" == "${ORCA_USER_DATA_PATH:-$HOME/.config/orca}" ]]
""" + body)
        node = self.bin / "fake-node"
        self.executable(node, 'exec bash "$@"')
        digest = hashlib.sha256(node.read_bytes()).hexdigest()
        (slot / ".runtime-node").write_text(digest)
        runtime = directory / "runtimes" / f"node-{digest}" / "bin"
        runtime.mkdir(parents=True, exist_ok=True)
        shutil.copy(node, runtime / "node")


class Snapshot(Sandbox):
    def setUp(self):
        super().setUp()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.snapshot()

    def snapshot(self, **kwargs):
        return self.command("bash", APP / "scripts/snapshot.sh", self.repo, **kwargs)

    def git(self, *args):
        return self.command("git", "-C", self.repo, *args)

    def test_tracked_and_reincluded_files(self):
        names = ["secrets.yaml", "nested/secrets.yaml", "nested/.storage/users",
                 "nested/.ssh/identity", "logs/ha.db-wal", "multi\nline.pem",
                 "nested/.env.production", "foo.KEY", "auth.sqlite3", "nested/id_ed25519",
                 ".git-credentials", "nested/.NETRC", "nested/.npmrc", "private.p8",
                 "nested/credentials.json", "nested/.aws/credentials", "nested/.config/gh/hosts.yml"]
        for name in names:
            path = self.repo / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        self.git("add", "-f", "--", *names)
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "fixtures")
        for name in names:
            (self.repo / name).write_text("changed")
        (self.repo / "nested/.gitignore").write_text("!*.key\n!.npmrc\n!.pypirc\n")
        (self.repo / "nested/new.key").touch()
        (self.repo / "nested/.pypirc").touch()
        (self.repo / "config.yaml").touch()
        self.snapshot()
        self.assertEqual(self.git("diff", "--name-only", "HEAD^", "HEAD").splitlines(),
                         ["config.yaml", "nested/.gitignore"])
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.snapshot()
        self.assertEqual(self.git("rev-list", "--count", "HEAD"), "3")

    def test_snapshot_ignores_credential_files_without_skipping_normal_config(self):
        names = [
            ".git-credentials", ".netrc", "_netrc", "node/.npmrc", "python/.pypirc",
            ".envrc", ".htpasswd", "secrets.yaml.bak", "esphome/secrets.yml~",
            ".secrets.yaml.swp", "private.ppk", "keys/private.p8", "android.keystore",
            "vault.kdbx", "client.ovpn", "cloud/client_secret_test.json", "credentials.yaml",
            "nested/.docker/config.json", "nested/.config/gh/hosts.yml", ".gnupg/keyring",
            ".kube/config", ".aws/config", "private/auth.json", "private/tokens.json",
        ]
        for name in names:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        for name in ("configuration.yaml", "automations.yaml", "secrets.example.yaml", "package.json"):
            (self.repo / name).touch()
        self.snapshot()
        self.assertCountEqual(self.git("ls-files").splitlines(), [
            ".gitignore", "configuration.yaml", "automations.yaml", "secrets.example.yaml", "package.json",
        ])
        self.assertCountEqual(self.git("check-ignore", "--", *names).splitlines(), names)

    def test_snapshot_upgrades_existing_ignore_rules_once(self):
        ignore = self.repo / ".gitignore"
        original = "personal/\n# managed by the Orca ADE app (git_snapshot v2)\nsecrets.yaml\n"
        ignore.write_text(original)
        self.snapshot()
        updated = ignore.read_text()
        self.assertTrue(updated.startswith(original))
        for rule in ("secrets.yaml", ".git-credentials", ".netrc", ".npmrc"):
            self.assertEqual(updated.splitlines().count(rule), 1)
        head = self.git("rev-parse", "HEAD")
        self.snapshot()
        self.assertEqual(ignore.read_text(), updated)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)

    def test_staged_changes_remain_staged(self):
        (self.repo / "secrets.yaml").touch()
        self.git("add", "-f", "secrets.yaml")
        self.snapshot()
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "secrets.yaml")
        self.assertEqual(self.git("rev-list", "--count", "HEAD"), "1")

    def test_failed_commit_leaves_index_clean(self):
        self.executable(self.repo / ".git/hooks/pre-commit", "exit 1")
        (self.repo / "config.yaml").touch()
        self.snapshot(success=False)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertFalse((self.repo / ".git/index.lock").exists())


class Backup(Sandbox):
    def test_only_top_level_runtime_paths_are_filtered(self):
        runtime = ("orca-server", "orca-server.previous", "orca-server.install.Abc123XY",
                   "orca/.npm-global", "orca/.cache", "orca/.npm/_cacache", "orca/.npm/_logs")
        keep = ["data/orca/session", "data/orca/.npm/other", "data/orca-server-notes",
                "data/orca-server.install.notes", "config/AGENTS.md", "data/options.json"]
        for prefix in ("config", "config/skills", "data/orca/projects",
                       "data/orca/projects/local_orca_ade", "data/orca/projects/apps/data/local_orca_ade"):
            keep.extend(f"{prefix}/{name}/sample" for name in runtime)
        for name in keep + [f"data/{path}/sample" for path in runtime]:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("sample")
        for legacy in (False, True):
            for repo in ("local", "0123abcd"):
                with self.subTest(legacy=legacy, repository=repo):
                    backup = self.root / f"backup-{legacy}-{repo}"
                    copy_backup(self.root, backup, legacy=legacy, repository=repo)
                    for name in runtime:
                        self.assertFalse((backup / "data" / name).exists(), name)
                    actual = {str(p.relative_to(backup)) for p in backup.rglob("*") if p.is_file()}
                    self.assertEqual(actual, set(keep))


class Installer(Sandbox):
    def setUp(self):
        super().setUp()
        self.target = self.root / "server"
        self.launcher = self.target / "bin/orca-ide"
        self.executable(self.bin / "uname", "echo x86_64")
        self.executable(self.bin / "curl", """
while [[ "$1" != -o ]]; do shift; done
cp "$HOME/${3##*/}" "$2"
""")
        self.sums = self.root / "orca-server-sha256sums.txt"
        self.installer = self.root / "install-orca.sh"
        self.installer.write_text((APP / "install-orca.sh").read_text().replace(
            "/opt/orca-ha/scripts", str(APP / "scripts")))
        self.pins = self.root / "orca-checksums.json"
        self.bundle()

    def bundle(self, arch="x64", version="1.0.0", body='[[ "$*" == "serve --help" ]] && echo --refuse-public'):
        self.name = f"orca-server-linux-{arch}.tar.gz"
        archive = self.root / self.name
        self.executable(self.bin / "stub", body)
        tree = self.root / "tree"
        self.server_bundle(tree, version, body)
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(tree, "server")
            tar.add(self.bin / "stub", "server/bin/orca-ide")
        self.line = hashlib.sha256(archive.read_bytes()).hexdigest() + "  " + self.name + "\n"
        self.sums.write_text(self.line)

    def install(self, version, **kwargs):
        arch = self.name.split("-")[-1].split(".")[0]
        pins = {"version": version, "x64": "a" * 64, "arm64": "b" * 64,
                "browser": {"amd64": "c" * 64, "arm64": "d" * 64}}
        pins[arch] = self.line[:64]
        self.pins.write_text(json.dumps(pins, indent=2) + "\n")
        return self.command("bash", self.installer, version, self.target, **kwargs)

    def test_replaced_archive_and_matching_upstream_list_are_rejected_before_probe(self):
        self.install("1.0.0")
        original = self.launcher.read_bytes()
        pins = json.loads(self.pins.read_text())
        pins["version"] = "1.0.1"
        self.pins.write_text(json.dumps(pins, indent=2) + "\n")
        self.bundle(body=f'touch "{self.root}/executed"; echo --refuse-public')
        self.command("bash", self.installer, "1.0.1", self.target, success=False)
        self.assertFalse((self.root / "executed").exists())
        self.assertEqual(self.launcher.read_bytes(), original)
        self.assertFalse((self.root / "server.previous").exists())

    def test_download_must_match_both_the_pin_and_release_list(self):
        self.install("1.0.0")
        original = self.line
        self.bundle(body="echo --refuse-public")
        self.sums.write_text(original)
        self.line = original
        self.install("1.0.1", success=False)
        self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.0.0")

    def test_invalid_or_missing_pins_stop_before_download(self):
        self.executable(self.bin / "curl", 'touch "$HOME/downloaded"; exit 1')
        for contents in (None, "{}", "invalid", '{"version":"1.0.0","x64":"' + "a" * 64 + '"}'):
            if contents is not None:
                self.pins.write_text(contents)
            self.command("bash", self.installer, "1.0.0", self.target, success=False)
            self.assertFalse((self.root / "downloaded").exists())

    def test_same_version_cache_needs_matching_verified_archive_marker(self):
        self.install("1.0.0")
        marker = self.target / ".orca-server-sha256"
        self.assertEqual(marker.read_text().strip(), self.line[:64])
        marker.unlink()
        self.assertIn("tar.gz: OK", self.install("1.0.0"))
        marker.write_text("0" * 64)
        self.assertIn("tar.gz: OK", self.install("1.0.0"))
        self.sums.unlink()
        self.assertIn("already installed", self.install("1.0.0"))

    def stage_upgrade(self, body):
        self.bundle(body='''if [[ "$*" == "serve --help" ]]; then echo --refuse-public; exit 0; fi
echo "fallback $*"''')
        self.install("1.0.0")
        self.bundle(version="1.0.1", body='''if [[ "$*" == "serve --help" ]]; then echo --refuse-public; exit 0; fi
''' + body)
        self.install("1.0.1")
        self.assertTrue((self.root / "server.previous/bin/orca-ide").is_file())

    def launch(self, port=0, timeout=2, **kwargs):
        driver = """import sys
sys.path.insert(0, sys.argv[1])
from start_orca import start
sys.exit(start(sys.argv[2], int(sys.argv[3]), sys.argv[5:], timeout=float(sys.argv[4])))
"""
        return self.command("python3", "-c", driver, APP / "scripts", self.target, str(port),
                            str(timeout), "--port", str(port), "--refuse-public", **kwargs)

    def test_cached_install_is_probed_and_repaired(self):
        self.install("1.0.0")
        self.executable(self.launcher, "exit 1")
        self.sums.write_text("")
        self.install("1.0.0", success=False)
        self.assertTrue(self.launcher.is_file())
        self.sums.write_text(self.line)
        self.assertIn("tar.gz: OK", self.install("1.0.0"))
        self.assertIn("--refuse-public", self.command(self.launcher, "serve", "--help"))
        self.assertFalse((self.root / "server.previous").exists())

    def test_broken_fallback_does_not_block_healthy_offline_start(self):
        self.stage_upgrade("echo ok")
        previous = self.root / "server.previous"
        self.executable(previous / "bin/orca-ide", "exit 1")
        self.sums.unlink()
        self.assertIn("already installed", self.install("1.0.1"))
        self.assertFalse(previous.exists())
        copies = list(self.root.glob("server.install.????????/previous/.orca-server-version"))
        self.assertEqual([path.read_text().strip() for path in copies], ["1.0.0"])
        self.assertEqual(self.command(self.launcher), "ok")

    def test_missing_fallback_launcher_allows_next_upgrade(self):
        self.stage_upgrade("echo ok")
        previous = self.root / "server.previous"
        (previous / "bin/orca-ide").unlink()
        self.bundle(version="1.0.2")
        self.install("1.0.2")
        self.assertEqual((previous / ".orca-server-version").read_text().strip(), "1.0.1")

    def test_failed_repair_keeps_both_copies(self):
        self.stage_upgrade("echo ok")
        previous = self.root / "server.previous"
        (previous / "bin/orca-ide").unlink()
        self.launcher.unlink()
        self.sums.unlink()
        self.install("1.0.1", success=False)
        for directory in (previous, self.target):
            self.assertTrue((directory / ".orca-server-version").is_file())

    def test_symlinked_fallback_is_refused(self):
        self.install("1.0.0")
        (self.root / "server.previous").symlink_to(self.target)
        self.assertIn("symlinked", self.install("1.0.0", success=False))
        self.assertTrue(self.launcher.is_file())

    def test_early_exit_restores_previous_once_and_retries_pin_next_start(self):
        self.stage_upgrade("echo private-output >&2; exit 17")
        # A restart before the launch decision must preserve the rollback copy.
        self.install("1.0.1")
        output = self.launch()
        self.assertNotIn("private-output", output)
        self.assertEqual(output.count("fallback --port 0 --refuse-public"), 1)
        self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.0.0")
        self.assertFalse((self.root / "server.previous").exists())
        self.assertIn("tar.gz: OK", self.install("1.0.1"))

    def test_no_readiness_or_closed_port_times_out(self):
        self.stage_upgrade('echo "Orca server ready"; exec sleep 30')
        self.assertIn("fallback", self.launch(timeout=1.5))

    def test_open_port_without_readiness_keeps_candidate_output_private(self):
        self.stage_upgrade('echo private-output; exec sleep 30')
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            output = self.launch(sock.getsockname()[1], timeout=1.5)
        self.assertIn("fallback", output)
        self.assertNotIn("private-output", output)
        self.assertNotIn("upgrade confirmed", output)

    def test_corrupt_runtime_is_not_executed_on_start_or_rollback(self):
        self.stage_upgrade("echo unexpected")
        node, = self.target.glob("runtimes/*/bin/node")
        self.executable(node, 'touch "$HOME/unverified"')
        self.assertIn("fallback", self.launch())
        self.assertFalse((self.root / "unverified").exists())
        marker = self.target / "orcad/.runtime-node"
        marker.write_text("../escape")
        self.launch(success=False)
        marker.unlink()
        marker.symlink_to(self.root / "outside")
        self.launch(success=False)

    def test_operator_stop_preserves_pending_upgrade(self):
        self.stage_upgrade('touch "$HOME/starting"; exec sleep 10')
        with subprocess.Popen(["python3", APP / "scripts/start_orca.py", self.target, "0"],
                              cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True) as process:
            for _ in range(100):
                if (self.root / "starting").exists():
                    break
                time.sleep(0.03)
            process.terminate()
            output, _ = process.communicate(timeout=5)
        self.assertTrue((self.root / "starting").exists())
        self.assertNotIn("fallback", output)
        self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.0.1")
        self.assertTrue((self.root / "server.previous").is_dir())

    def test_superseded_upgrade_keeps_original_fallback(self):
        self.stage_upgrade("exit 17")
        self.bundle(version="1.0.2")
        self.install("1.0.2")
        self.assertIn("fallback", self.launch())
        self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.0.0")

    def test_damaged_newer_install_is_never_downgraded(self):
        self.bundle(version="1.0.2")
        self.install("1.0.2")
        self.launcher.unlink()
        self.install("1.0.1", success=False)
        self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.0.2")

    def test_confirmed_exit_propagates_without_rollback(self):
        self.stage_upgrade('echo "Orca server ready"; sleep 2; exit 17')
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            result = subprocess.run(
                ["python3", APP / "scripts/start_orca.py", self.target, str(sock.getsockname()[1])],
                cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, timeout=10)
        self.assertEqual(result.returncode, 17)
        self.assertIn("upgrade confirmed", result.stdout)
        self.assertNotIn("fallback", result.stdout)
        self.assertFalse((self.root / "server.previous").exists())

    def test_upgrade_waits_for_real_readiness_and_preserves_output(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.stage_upgrade("""exec python3 -u - "$2" <<'PY'
import socket, sys, time
with socket.socket() as sock:
    sock.bind(("127.0.0.1", int(sys.argv[1])))
    sock.listen()
    print("Orca server ", end="")
    time.sleep(0.1)
    print("ready")
    sock.accept()[0].close()
    time.sleep(1.5)
    print("still running")
PY""")
        output = self.launch(port, timeout=4)
        self.assertIn("Orca server ready", output)
        self.assertIn("still running", output)
        self.assertNotIn("fallback", output)
        self.assertFalse((self.root / "server.previous").exists())
        self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.0.1")

    def test_arm64_package_and_unknown_architecture(self):
        self.executable(self.bin / "uname", "echo aarch64")
        self.bundle("arm64")
        self.assertIn("orca-server-linux-arm64.tar.gz: OK", self.install("1.0.0"))
        self.executable(self.bin / "uname", "echo armv7l")
        self.install("1.0.1", success=False)

    def test_broken_or_incompatible_bundle_never_replaces_server(self):
        self.install("1.0.0")
        original = self.launcher.read_bytes()
        for body in ["exit 1", "echo --allow-public"]:
            with self.subTest(body=body):
                self.bundle(body=body)
                self.install("1.0.1", success=False)
                self.assertEqual(self.launcher.read_bytes(), original)
                self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.0.0")
                self.assertFalse(list(self.root.glob("server.install.*")))

    def test_exact_checksum_and_recovery(self):
        self.bundle(version="1.2.10")
        self.install("1.2.10")
        self.target.rename(self.root / "server.previous")
        self.sums.unlink()
        self.install("1.2.9")
        self.install("1.2.10")
        self.assertTrue(self.launcher.is_file())
        self.install("1.2.11", success=False)
        self.bundle(version="1.2.11")
        for bad in [self.line.strip() + ".bak\n", self.line * 2, "0" * 64 + self.line[64:],
                    "invalid  " + self.name, ""]:
            with self.subTest(bad=bad):
                self.sums.write_text(bad)
                self.install("1.2.11", success=False)
                self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.2.10")
                self.assertTrue(self.launcher.is_file())
        self.sums.write_text(self.line)
        self.install("1.2.11")
        self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.2.11")

    def test_failed_activation_restores_old_install(self):
        self.install("1.0.0")
        self.bundle(version="1.0.1")
        self.executable(self.bin / "mv", """
[[ "$2" != */new ]] || exit 1
exec /bin/mv "$@"
""")
        self.install("1.0.1", success=False)
        self.assertTrue(self.launcher.is_file())
        self.assertEqual((self.target / ".orca-server-version").read_text().strip(), "1.0.0")


class Startup(Sandbox):
    def setUp(self):
        super().setUp()
        # Relocate the app mounts, replacing only the external server and HA API.
        for folder in ("config", "share/orca", "data/orca", "usr/local/bin"):
            (self.root / folder).mkdir(parents=True)
        shutil.copytree(APP / "ha", self.root / "opt/orca-ha")
        shutil.copytree(APP / "scripts", self.root / "opt/orca-ha/scripts")
        browser = self.root / "opt/orca-ha/scripts/browser.py"
        body = browser.read_text()
        for path in ("/data/", "/opt/orca-ha", "/opt/Orca", "/usr/local/bin/orca-ide", "/usr/bin/orca-ide"):
            body = body.replace(path, str(self.root) + path)
        browser.write_text(body)
        script = (APP / "run.sh").read_text()
        for path in ("/data/", "/opt/orca-ha", "/share/", "/homeassistant", "/usr/local/bin/orca", "/install-orca.sh"):
            script = script.replace(path, str(self.root) + path)
        script = script.replace("CONFIG_DIR=/config", f"CONFIG_DIR={self.root}/config")
        self.entry = self.root / "run.sh"
        self.entry.write_text(script)
        self.executable(self.root / "install-orca.sh", "exit 0")
        self.server_bundle(self.root / "data/orca-server", "1.2.3", """
[[ "$TEST_VALUE" = "from options" && -z "${SHARED_SETTING:-}" ]]
printf '%s\\n' "$@"
""")
        (self.root / "data/orca-server/.orca-server-version").write_text("1.2.3")
        self.executable(self.root / "data/orca-server/bin/orca-ide", "exit 77")
        self.executable(self.bin / "curl", """
case "$*" in
  *network/info*) echo '{"data":{"interfaces":[{"type":"ethernet","interface":"eth0","primary":true},{"type":"wireless","interface":"wlan0","ipv4":{"address":["192.168.5.2/24"]}}]}}' ;;
  *) echo 405 ;;
esac
""")
        self.executable(self.bin / "gh", "exit 1")
        self.env.update(ORCA_DEFAULT_VERSION="1.2.3", SUPERVISOR_TOKEN="fixture")
        (self.root / "share/orca/agent.env").write_text("SHARED_SETTING=ignore")
        (self.root / "data/orca/agent.env").write_text("TEST_VALUE=lower")
        self.options = dict(mobile_pairing=True, install_agents=[],
                            env_vars=[dict(name="TEST_VALUE", value="from options")])

    def start(self):
        (self.root / "data/options.json").write_text(json.dumps(self.options))
        output = self.command("bash", self.entry)
        self.assertNotIn("from options", output)
        self.assertNotIn("fixture", output)
        return output.splitlines()

    def test_agent_browser_guidance_follows_opt_in_across_restarts(self):
        instructions = self.root / "data/orca/.codex/AGENTS.md"
        # The fixture has no browser pins, so startup falls back to headless.
        self.options["enable_browser"] = True
        self.start()
        self.assertIn("orca-browser-check", instructions.read_text())
        self.options["enable_browser"] = False
        self.start()
        self.assertNotIn("orca-browser-check", instructions.read_text())

    def test_profile_and_update_ownership(self):
        self.env.update(ORCA_SERVE_SUPERVISOR_IPC="1", ORCA_SERVE_SUPERVISED="1",
                        ORCA_USER_DATA_PATH=str(self.root / "profile"))
        self.start()

    def test_desktop_control_requires_a_desktop_offer(self):
        self.options.update(mobile_pairing=False, extra_args=["--grant-desktop-control"])
        self.assertIn("--grant-desktop-control", self.start())
        self.executable(self.bin / "curl", "exit 1")
        self.assertNotIn("--grant-desktop-control", self.start())

    def test_setup_and_flags(self):
        for _ in range(2):
            self.assertEqual(self.start()[-8:], ["--port", "6768", "--bind", "0.0.0.0",
                                                 "--pairing-address", "192.168.5.2", "--mobile-pairing", "--refuse-public"])
        home = self.root / "data/orca"
        self.assertFalse((home / ".pi/agent/mcp.json").exists())
        for name in (".claude.json", ".config/opencode/opencode.json"):
            self.assertEqual((home / name).stat().st_mode & 0o777, 0o600)
        self.assertEqual((home / ".codex/config.toml").read_text().count("[mcp_servers.homeassistant]"), 1)
        self.assertTrue((home / ".codex/skills/home-assistant/SKILL.md").is_file())
        self.options.update(extra_args=["--no-pairing", "--refuse-public"])
        args = self.start()
        self.assertNotIn("--mobile-pairing", args)
        self.assertEqual(args.count("--refuse-public"), 1)
        self.assertIn("--no-pairing", args)

    def test_auto_pairing_checks_all_addresses_on_primary_interface(self):
        self.executable(self.bin / "curl", """cat <<'EOF'
{"data":{"interfaces":[
  {"type":"wireless","interface":"wlan0","ipv4":{"address":["192.168.1.2/24"]}},
  {"type":"ethernet","interface":"docker0","primary":true,"ipv4":{"address":["172.17.0.1/16"]}},
  {"type":"ethernet","interface":"eth1","primary":true,"connected":false,"ipv4":{"address":["10.1.1.1/24"]}},
  {"type":"ethernet","interface":"eth0","primary":true,"ipv4":{"address":[
    "bad","::1","0.0.0.0","127.0.0.1","169.254.1.5/16","224.0.0.1","10.0.0.2/24"]}}
]}}
EOF""")
        args = self.start()
        self.assertEqual(args[args.index("--pairing-address") + 1], "10.0.0.2")

    def test_no_host_address_preserves_access_without_container_link(self):
        self.options["extra_args"] = ["--mobile-pairing"]
        self.executable(self.bin / "ip", 'echo "default src 172.30.0.9"')
        for reply in ("malformed", '{"data":{"interfaces":[]}}',
                      '{"data":{"interfaces":[{"type":"ethernet","interface":"eth0",'
                      '"enabled":false,"ipv4":{"address":["10.1.2.3/24"]}}]}}'):
            with self.subTest(reply=reply):
                self.executable(self.bin / "curl", f"echo '{reply}'")
                args = self.start()
                self.assertIn("--no-pairing", args)
                self.assertNotIn("--mobile-pairing", args)
                self.assertNotIn("--pairing-address", args)
                self.assertTrue(any("pairing_address" in line for line in args))
                self.assertNotIn("172.30.0.9", " ".join(args))

    def test_manual_address_and_project_root(self):
        self.options.update(pairing_address="100.64.1.2", orca_version="0.0.1",
                            extra_args=["--project-root", "/share/projects"])
        self.executable(self.bin / "curl", "exit 1")
        args = self.start()
        self.assertIn("100.64.1.2", args)
        self.assertNotIn("0.0.1", " ".join(args))
        self.assertEqual(args[-3:], ["--project-root", "/share/projects", "--refuse-public"])

    def assert_rejected_before_install(self, **options):
        self.executable(self.root / "install-orca.sh", 'touch "$HOME/installed"')
        (self.root / "data/options.json").write_text(json.dumps({**self.options, **options}))
        output = self.command("bash", self.entry, success=False)
        self.assertFalse((self.root / "data/orca/installed").exists())
        return output

    def test_reserved_arguments_rejected_before_install(self):
        flags = ("--json", "--recipe-json", "--port", "--bind", "--pairing-address",
                 "--supervise", "--reclaim-stale-lock", "--data-root", "--help",
                 "--version", "-h", "-v", "--web-client-root", "--force", "--yes", "--allow-public")
        arguments = [flag + suffix for flag in flags for suffix in ("", "=private-value", " private-value")]
        for arg in [*arguments, "--allow-public=true"]:
            with self.subTest(arg=arg):
                output = self.assert_rejected_before_install(extra_args=[arg])
                self.assertIn("extra_args", output)
                self.assertNotIn("private-value", output)

    def test_extra_arguments_cannot_consume_the_public_access_guard(self):
        for args in (["--project-root"], ["--project-root", "--no-pairing"],
                     ["--grant-desktop-control"], ["--web-client-root", "/tmp"]):
            self.assertIn("extra_args", self.assert_rejected_before_install(extra_args=args))

    def test_pairing_switch_and_client_type(self):
        self.options.update(show_pairing_on_start=True, mobile_pairing=False)
        desktop = self.start()
        self.assertIn("--pairing-address", desktop)
        self.assertNotIn("--mobile-pairing", desktop)
        self.assertNotIn("--no-pairing", desktop)

        self.options.update(show_pairing_on_start=False, mobile_pairing=True)
        self.options["env_vars"].append(dict(name="SHOW_PAIRING_ON_START", value="true"))
        self.executable(self.bin / "curl", 'case "$*" in *network/info*) touch "$HOME/queried";; esac')
        self.executable(self.bin / "ip", "exit 1")
        args = self.start()
        self.assertFalse((self.root / "data/orca/queried").exists())
        self.assertEqual(args[-6:], ["--port", "6768", "--bind", "0.0.0.0",
                                    "--no-pairing", "--refuse-public"])

    def test_no_pairing_takes_priority_over_manual_flags(self):
        self.options.update(show_pairing_on_start=True, extra_args=[
            "--mobile-pairing", "--no-pairing", "--no-pairing", "--refuse-public",
        ])
        args = self.start()
        self.assertNotIn("--mobile-pairing", args)
        self.assertEqual(args.count("--no-pairing"), 1)
        self.assertEqual(args[-1], "--refuse-public")

    def test_invalid_options_fail_before_install(self):
        for options in (dict(enable_browser="true"), dict(enable_browser=None),
                        dict(enable_local_speech="true"), dict(enable_local_speech=None),
                        dict(show_pairing_on_start="false"), dict(show_pairing_on_start=None),
                        dict(mobile_pairing="false"), dict(extra_args=["--no-pairing=false"]),
                        dict(extra_args=["--"]), dict(extra_args=["--no-pairing\n--allow-public"]),
                        dict(pairing_address="--json"), dict(pairing_address="host\nother")):
            with self.subTest(options=options):
                self.assertIn("invalid app configuration", self.assert_rejected_before_install(**options))

    def test_local_speech_only_exposed_after_successful_opt_in(self):
        installer = self.root / "opt/orca-ha/scripts/install-speech.sh"
        self.executable(installer, """
[[ -z "${SUPERVISOR_TOKEN+x}" && -z "${NPM_CONFIG_PREFIX+x}" ]]
touch "$HOME/speech-installed"
mkdir -p "$1/node_modules"
""")
        self.server_bundle(self.root / "data/orca-server", "1.2.3", """
printf '%s\\n' "${ORCA_SPEECH_RECOGNIZER_DIR-unset}" > "$HOME/speech-dir"
""")
        home = self.root / "data/orca"
        installed = home / "speech-installed"
        exposed = home / "speech-dir"
        link = self.root / "data/orca-server/node_modules"
        modules = self.root / "data/orca-speech/node_modules"
        self.env["ORCA_SPEECH_RECOGNIZER_DIR"] = "/inherited"
        self.options["env_vars"].append(dict(name="ORCA_SPEECH_RECOGNIZER_DIR", value="/override"))
        self.start()
        self.assertFalse(installed.exists())
        self.assertFalse(link.is_symlink())
        self.assertEqual(exposed.read_text().strip(), "unset")

        self.options["enable_local_speech"] = True
        self.start()
        self.assertTrue(installed.exists())
        self.assertEqual(exposed.read_text().strip(), str(modules))
        self.assertEqual(link.readlink(), modules)
        self.start()
        self.assertEqual(link.readlink(), modules)

        model = home / ".config/orca/speech-models/model.bin"
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b"download")
        self.options["enable_local_speech"] = False
        self.start()
        self.assertFalse(link.is_symlink())
        self.assertTrue(modules.is_dir())
        self.assertEqual(model.read_bytes(), b"download")
        self.assertEqual(exposed.read_text().strip(), "unset")

        self.options["enable_local_speech"] = True
        self.start()
        self.executable(installer, "exit 1")
        self.assertTrue(any("Local speech unavailable" in line for line in self.start()))
        self.assertFalse(link.is_symlink())
        self.assertTrue(modules.is_dir())
        self.assertEqual(model.read_bytes(), b"download")
        self.assertEqual(exposed.read_text().strip(), "unset")

    def test_speech_preserves_unmanaged_paths(self):
        link = self.root / "data/orca-server/node_modules"
        self.executable(self.root / "opt/orca-ha/scripts/install-speech.sh", 'mkdir -p "$1/node_modules"')
        self.options["enable_local_speech"] = True
        link.symlink_to(self.root / "unrelated")
        self.assertTrue(any("Local speech unavailable" in line for line in self.start()))
        self.assertEqual(link.readlink(), self.root / "unrelated")
        link.unlink()
        link.mkdir()
        self.assertTrue(any("Local speech unavailable" in line for line in self.start()))
        self.assertEqual(list(link.iterdir()), [])

    def test_entrypoint_restores_server_with_same_flags_and_home(self):
        server = self.root / "data/orca-server"
        previous = self.root / "data/orca-server.previous"
        server.rename(previous)
        (previous / "node_modules").symlink_to(self.root / "data/orca-speech/node_modules")
        self.server_bundle(server, "1.2.4", """
printf '%s\\n' "$@" > "$HOME/attempted-flags"
echo "private startup output" >&2
exit 1
""")
        (server / ".orca-server-version").write_text("1.2.4")
        self.options["extra_args"] = ["--no-pairing"]
        lines = self.start()
        attempted = (self.root / "data/orca/attempted-flags").read_text().splitlines()
        self.assertEqual(lines[-len(attempted):], attempted)
        self.assertIn("--no-pairing", attempted)
        self.assertIn("--refuse-public", attempted)
        self.assertNotIn("private startup output", lines)
        self.assertTrue(any("restoring the previous server" in line for line in lines))
        self.assertFalse(previous.exists())
        self.assertFalse((server / "node_modules").is_symlink())

    def test_backup_restore_rebuilds_binaries_and_keeps_user_choices(self):
        self.options["install_agents"] = ["pi"]
        self.executable(self.bin / "npm", """
echo installed >> "$HOME/attempts"
printf '%s\\n' '#!/bin/bash' 'echo offered >> "$HOME/packages"' > "$NPM_CONFIG_PREFIX/bin/pi"
chmod +x "$NPM_CONFIG_PREFIX/bin/pi"
""")
        # Replace the server download with the same test launcher after restore.
        shutil.copytree(self.root / "data/orca-server", self.bin / "bundle")
        self.executable(self.root / "install-orca.sh", """
[[ -d "$2" ]] || cp -a "${PATH%%:*}/bundle" "$2"
""")
        home = self.root / "data/orca"
        (self.root / "config/AGENTS.md").write_text("Personal instructions\n")
        (home / "session").write_text("saved")
        self.start()
        excluded = ["orca-server", "orca-server.previous", "orca-server.install.Abc123XY",
                    "orca/.npm-global", "orca/.cache", "orca/.npm/_cacache", "orca/.npm/_logs",
                    "orca-speech", "orca/.config/orca/speech-models"]
        for path in excluded:
            (self.root / "data" / path).mkdir(parents=True, exist_ok=True)
        backup = self.root / "backup"
        copy_backup(self.root, backup)
        for path in excluded:
            self.assertFalse((backup / "data" / path).exists(), path)
        for folder in ("data", "config"):
            (self.root / folder).rename(self.root / f"old-{folder}")
            (backup / folder).rename(self.root / folder)
        self.assertEqual(json.loads((self.root / "data/options.json").read_text()), self.options)
        self.start()
        self.assertEqual((home / "session").read_text(), "saved")
        self.assertIn("Personal instructions", (home / ".codex/AGENTS.md").read_text())
        self.assertEqual((home / "attempts").read_text().splitlines(), ["installed"] * 2)
        self.assertEqual((home / "packages").read_text().splitlines(), ["offered"] * 5)
        self.assertTrue((home / ".npm-global/bin/pi").is_file())

    def test_port_cannot_be_overridden_by_env_vars(self):
        self.options["env_vars"].append(dict(name="PORT", value="override"))
        self.assertIn("6768", self.start())

    def test_ssh_trust_is_private(self):
        home = self.root / "data/orca"
        ssh = home / ".ssh"
        ssh.mkdir()
        (ssh / "config").write_text(f"Include {ssh}/orca_identities\nHost personal\n")
        for mount in ["share", "homeassistant"]:
            shared = self.root / mount / ".ssh"
            shared.mkdir(parents=True)
            (shared / "known_hosts").write_text("untrusted\n")
            key = shared / "id_test"
            key.touch()
            key.chmod(0o644)
        self.start()
        self.assertEqual((ssh / "config").read_text(), "Host personal\n")
        self.assertFalse((ssh / "known_hosts").exists())
        self.assertFalse((ssh / "orca_identities").exists())
        for mount in ["share", "homeassistant"]:
            self.assertEqual((self.root / mount / ".ssh/id_test").stat().st_mode & 0o777, 0o644)

    def test_mcp_headers_and_permissions(self):
        home = self.root / "data/orca"
        self.options["install_agents"] = ["pi"]
        self.executable(self.bin / "npm", "exit 1")
        self.start()
        self.options["install_agents"] = []
        self.start()
        backup = self.root / "backup"
        copy_backup(self.root, backup)
        for path, reference in {
            ".pi/agent/mcp.json": "Bearer ${SUPERVISOR_TOKEN}",
            ".claude.json": "Bearer ${SUPERVISOR_TOKEN}",
            ".config/opencode/opencode.json": "Bearer {env:SUPERVISOR_TOKEN}",
            ".codex/config.toml": 'bearer_token_env_var = "SUPERVISOR_TOKEN"',
        }.items():
            for base in (home, backup / "data/orca"):
                self.assertNotIn("fixture", (base / path).read_text())
                self.assertIn(reference, (base / path).read_text())
                self.assertEqual((base / path).stat().st_mode & 0o777, 0o600)
        self.assertEqual(home.stat().st_mode & 0o777, 0o700)

    def test_mcp_offline_migration_preserves_other_entries(self):
        self.options["pairing_address"] = "192.168.5.2"
        self.env.pop("SUPERVISOR_TOKEN")
        home = self.root / "data/orca"
        paths = {
            home / ".claude.json": ("mcpServers", "Bearer ${SUPERVISOR_TOKEN}"),
            home / ".pi/agent/mcp.json": ("mcpServers", "Bearer ${SUPERVISOR_TOKEN}"),
            home / ".config/opencode/opencode.json": ("mcp", "Bearer {env:SUPERVISOR_TOKEN}"),
        }
        entry = {"url": "http://supervisor/core/api/mcp", "enabled": False,
                 "headers": {"Authorization": "Bearer fixture", "X-Test": "keep"}}
        for path, (section, _) in paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({section: {"homeassistant": entry, "custom": {"enabled": False}}}))
        self.start()
        for path, (section, reference) in paths.items():
            servers = json.loads(path.read_text())[section]
            self.assertEqual(servers["custom"], {"enabled": False})
            self.assertEqual(servers["homeassistant"], {
                **entry, "headers": {"Authorization": reference, "X-Test": "keep"}})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertFalse((home / ".codex/config.toml").exists())

    def test_mcp_preserves_user_entries_on_restart(self):
        self.options["install_agents"] = ["pi"]
        self.executable(self.bin / "npm", "exit 1")
        self.start()
        home = self.root / "data/orca"
        opencode = json.loads((home / ".config/opencode/opencode.json").read_text())
        opencode["mcp"]["homeassistant"].update(enabled=False, timeout=9876)
        settings = {
            ".config/opencode/opencode.json": json.dumps(opencode),
            ".pi/agent/mcp.json": json.dumps({"mcpServers": {"homeassistant": {
                "url": "https://example.invalid/mcp", "headers": {"Authorization": "Bearer custom"}}}}),
            ".claude.json": json.dumps({"mcpServers": {"homeassistant": {
                "url": "http://supervisor/core/api/mcp", "headers": {"Authorization": "Bearer ${OTHER}"}}}}),
            ".codex/config.toml": '# Custom\n[ mcp_servers."homeassistant" ]\nenabled = false\n',
        }
        for path, value in settings.items():
            (home / path).write_text(value)
        self.start()
        for path, value in settings.items():
            with self.subTest(path=path):
                self.assertEqual((home / path).read_text(), value)

    def test_mcp_skips_invalid_or_linked_files_and_adds_missing_entry(self):
        home = self.root / "data/orca"
        self.start()
        linked = home / ".claude.json"
        target = self.root / "external"
        target.write_text("{}")
        linked.unlink()
        linked.symlink_to(target)
        codex = home / ".codex/config.toml"
        codex.write_text("[invalid")
        pi = home / ".pi/agent/mcp.json"
        pi.write_text('{"invalid":')
        opencode = home / ".config/opencode/opencode.json"
        opencode.write_text('{"mcp":{"custom":{"enabled":false}}}')
        self.options["install_agents"] = ["pi"]
        self.executable(self.bin / "npm", "exit 1")
        self.start()
        self.assertTrue(linked.is_symlink())
        self.assertEqual(target.read_text(), "{}")
        self.assertEqual(codex.read_text(), "[invalid")
        self.assertEqual(pi.read_text(), '{"invalid":')
        servers = json.loads(opencode.read_text())["mcp"]
        self.assertEqual(servers["custom"], {"enabled": False})
        self.assertEqual(servers["homeassistant"]["url"], "http://supervisor/core/api/mcp")

    def test_all_direct_dependencies_are_pinned(self):
        self.options["install_agents"] = ["pi", "opencode", "claude", "codex"]
        self.executable(self.bin / "npm", """
echo "$*" >> "$HOME/attempts"
[[ "$NPM_CONFIG_USERCONFIG" == /dev/null && -z "${SUPERVISOR_TOKEN:-}" ]]
for name in pi opencode claude codex; do
  printf '%s\\n' '#!/bin/bash' 'echo "$*" >> "$HOME/packages"' > "$NPM_CONFIG_PREFIX/bin/$name"
  chmod +x "$NPM_CONFIG_PREFIX/bin/$name"
done
""")
        self.start()
        self.start()
        home = self.root / "data/orca"
        attempts = (home / "attempts").read_text().splitlines()
        pi_config = home / ".pi/agent/mcp.json"
        self.assertEqual(pi_config.stat().st_mode & 0o777, 0o600)
        packages = (home / "packages").read_text().splitlines()
        self.assertEqual(len(attempts), 4)
        self.assertEqual(len(packages), 5)
        policies = {
            "@earendil-works/pi-coding-agent": ["--ignore-scripts"],
            "@openai/codex": ["--ignore-scripts"],
            "opencode-ai": ["--allow-scripts=opencode-ai", "--strict-allow-scripts"],
            "@anthropic-ai/claude-code": ["--allow-scripts=@anthropic-ai/claude-code", "--strict-allow-scripts"],
        }
        for args in attempts:
            command, mode, spec, *flags = args.split()
            self.assertEqual((command, mode), ("install", "-g"))
            name, version = spec.rsplit("@", 1)
            self.assertRegex(version, r"^[0-9]+[.][0-9]+[.][0-9]+(?:-[a-z0-9.]+)?$")
            self.assertEqual(flags, policies.pop(name))
        self.assertFalse(policies)
        for args in packages:
            self.assertRegex(args, r"^install npm:[^ ]+@[0-9]+[.][0-9]+[.][0-9]+$")

    def test_agent_smoke_checks_all_agents_and_detects_a_broken_cli(self):
        test = (APP.parent / "scripts/smoke_agents.sh").read_text()
        test = test.replace("/data/options.json", str(self.root / "data/options.json"))
        test = test.replace("/opt/orca-ha", str(self.root / "opt/orca-ha"))
        script = self.root / "smoke_agents.sh"
        script.write_text(test)
        self.env.pop("SUPERVISOR_TOKEN")
        self.env["NPM_CONFIG_PREFIX"] = str(self.root / ".npm-global")
        choices = yaml.safe_load((APP / "config.yaml").read_text())["schema"]["install_agents"][0]
        agents = choices.removeprefix("list(").removesuffix(")?").split("|")
        self.executable(self.bin / "npm", """
case "$3" in
  opencode-ai@*) name=opencode ;;
  @earendil-works/pi-coding-agent@*) name=pi ;;
  @openai/codex@*) name=codex ;;
  @anthropic-ai/claude-code@*) name=claude ;;
  *) exit 1 ;;
esac
echo "$name" >> "$HOME/installed"
printf '%s\\n' '#!/bin/bash' "echo ${3##*@}" > "$NPM_CONFIG_PREFIX/bin/$name"
chmod +x "$NPM_CONFIG_PREFIX/bin/$name"
""")
        self.command("bash", script)
        self.assertCountEqual((self.root / "installed").read_text().splitlines(), agents)
        (self.root / ".npm-global").rename(self.root / "previous")
        self.executable(self.bin / "npm", "exit 1")
        self.command("bash", script, success=False)

    def test_pinned_agent_retry_and_restore(self):
        self.options["install_agents"] = ["codex"]
        self.executable(self.bin / "npm", """
echo "$*" >> "$HOME/attempts"
[[ -z "${SUPERVISOR_TOKEN:-}" && -z "${TEST_VALUE:-}" ]] || exit 2
[[ -f "$HOME/ready" ]] || exit 1
touch "$NPM_CONFIG_PREFIX/bin/codex"
chmod +x "$NPM_CONFIG_PREFIX/bin/codex"
""")
        home = self.root / "data/orca"
        self.start()
        (home / "ready").touch()
        self.start()
        self.start()
        attempts = (home / "attempts").read_text().splitlines()
        self.assertEqual(len(attempts), 2)
        self.assertRegex(attempts[-1], r"@openai/codex@[0-9]+[.][0-9]+[.][0-9]+")
        self.assertIn("--ignore-scripts", attempts[-1])
        (home / ".npm-global/bin/codex").unlink()
        self.start()
        self.assertEqual(len((home / "attempts").read_text().splitlines()), 3)
