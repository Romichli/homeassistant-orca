"""Offline checks for browser opt-in, download verification and isolation."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import yaml

from orca_ade.scripts import browser, sync_agents


class Browser(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for name in ("ENTRY", "SERVER", "PINS", "LAUNCHER", "CACHE", "PROFILE", "RUNTIME"):
            stack.enter_context(patch.object(browser, name, root / name))
        for name in ("GUEST", "READY", "PACKAGE"):
            stack.enter_context(patch.object(browser, name, browser.RUNTIME / name))
        browser.SERVER.mkdir()
        (browser.SERVER / ".orca-server-version").write_text("1.2.3")
        self.digest = hashlib.sha256(b"valid").hexdigest()
        browser.PINS.write_text(json.dumps({"version": "1.2.3", "browser": {
            "amd64": self.digest, "arm64": self.digest}}))
        stack.enter_context(patch.object(browser.platform, "machine", return_value="x86_64"))
        stack.enter_context(patch.object(Path, "home", return_value=root))
        stack.enter_context(patch.object(browser.os, "chown"))
        self.free = stack.enter_context(patch.object(browser.shutil, "disk_usage",
                                                     return_value=SimpleNamespace(free=5000 * browser.MIB)))
        self.command = stack.enter_context(patch.object(browser.subprocess, "run"))
        # Fixtures may run as an unprivileged user on CI.
        stack.enter_context(patch.object(browser, "private_parent",
                                         side_effect=lambda p: p.mkdir(exist_ok=True)))

    def test_manifest_and_all_locales(self):
        app = Path(browser.__file__).parents[1]
        config = yaml.safe_load((app / "config.yaml").read_text())
        self.assertIs(config["options"]["enable_browser"], False)
        self.assertEqual(config["schema"]["enable_browser"], "bool")
        paths = list((app / "translations").glob("*.yaml"))
        self.assertGreaterEqual(len(paths), 21)
        for path in paths:
            translation = yaml.safe_load(path.read_text())
            self.assertEqual(set(translation["configuration"]), set(config["schema"]))
            self.assertEqual(set(translation["network"]), set(config["ports"]))

    def test_missing_space_or_mismatched_pin_never_activates(self):
        with self.assertRaises(ValueError):
            browser.prepare("1.2.2")
        self.free.return_value.free = 1024
        with self.assertRaises(OSError):
            browser.prepare("1.2.3")
        self.command.assert_not_called()
        self.assertFalse(browser.ENTRY.is_symlink())

    def test_bad_cache_and_bad_download_are_not_executed(self):
        browser.CACHE.mkdir()
        (browser.CACHE / "orca.deb").write_bytes(b"bad")
        def corrupt(args, **kwargs):
            self.assertEqual(args[0], "curl")
            Path(args[-2]).write_bytes(b"tampered")
        self.command.side_effect = corrupt
        with self.assertRaises(ValueError):
            browser.prepare("1.2.3")
        self.command.assert_called_once()
        self.assertFalse(browser.ENTRY.is_symlink())

    def test_cached_install_and_disable(self):
        browser.CACHE.mkdir()
        (browser.CACHE / "orca.deb").write_bytes(b"valid")
        def extract(args, **kwargs):
            self.assertEqual(args[:2], ["dpkg-deb", "-x"])
            executable = Path(args[-1]) / "opt/Orca/orca-ide"
            executable.parent.mkdir(parents=True)
            executable.touch(mode=0o755)
        self.command.side_effect = extract
        browser.prepare("1.2.3")
        self.command.assert_called_once()
        self.assertEqual(browser.ENTRY.readlink(), browser.LAUNCHER)
        browser.PROFILE.mkdir()
        link = browser.PROFILE / "orca-runtime.json"
        link.symlink_to(browser.READY)
        browser.reset()
        self.assertFalse(browser.RUNTIME.exists())
        self.assertFalse(browser.ENTRY.is_symlink())
        self.assertFalse(link.is_symlink())
        self.assertTrue((browser.CACHE / "orca.deb").is_file())
        link.symlink_to(browser.PROFILE / "other")
        browser.reset()
        self.assertTrue(link.is_symlink())

    def test_unmanaged_native_binary_blocks_startup(self):
        browser.ENTRY.write_bytes(b"native")
        browser.ENTRY.chmod(0o755)
        with self.assertRaises(ValueError):
            browser.check_launchers()
        browser.ENTRY.write_text("#!/bin/sh\nexit 1\n")
        browser.check_launchers()

    def test_reject_unsafe_metadata_and_profile(self):
        browser.GUEST.mkdir(parents=True)
        (browser.GUEST / "orca-runtime.json").symlink_to(browser.PINS)
        with self.assertRaises(ValueError):
            browser.publish_metadata("12345")
        self.assertFalse(browser.READY.exists())
        with self.assertRaises(ValueError):
            browser.launch("12345", "--user-data-dir=/tmp/untrusted")

    def test_browser_requires_both_capabilities(self):
        with patch.object(sync_agents, "request_local", side_effect=[
                {"capabilities": ["browser.headless.v1"]},
                {"capabilities": ["browser.headless.v1", "browser.screencast.v1"]}]) as check, \
                patch.object(sync_agents.time, "sleep"):
            self.assertEqual(sync_agents.check_browser(os.getppid()), 0)
            self.assertEqual(check.call_count, 2)

    def test_preview_has_separate_identity_and_port(self):
        from scripts.export_browser_preview import local_file, SLUG, PORT
        app = Path(browser.__file__).parents[1]
        config = yaml.safe_load(local_file("config.yaml", (app / "config.yaml").read_bytes()))
        self.assertNotIn("image", config)
        self.assertEqual(config["slug"], SLUG)
        self.assertEqual(config["stage"], "experimental")
        self.assertEqual(config["boot"], "manual")
        self.assertEqual(config["options"]["install_agents"], [])
        self.assertIs(config["options"]["enable_browser"], False)
        self.assertEqual(config["ports"], {f"{PORT}/tcp": PORT})
        self.assertIn(f"[PORT:{PORT}]", config["watchdog"])
        self.assertTrue(all(f"*_{SLUG}/" in line for line in config["backup_exclude"]))
        for name, line in (("Dockerfile", f"EXPOSE {PORT}"), ("run.sh", f"PORT={PORT}")):
            self.assertIn(line.encode(), local_file(name, (app / name).read_bytes()))
        dockerfile = (app / "Dockerfile").read_bytes()
        base = dockerfile.splitlines()[0].removeprefix(b"ARG BUILD_FROM=")
        self.assertTrue(local_file("Dockerfile", dockerfile).startswith(b"FROM " + base + b"\n"))
        for name in ("DOCS.md", "README.md", "scripts/smoke_serve.sh"):
            preview = local_file(name, (app / name).read_bytes())
            self.assertNotIn(b"6768", preview)
            self.assertNotIn(b"Supervisor downloads the versioned app image", preview)
        for path in (app / "translations").glob("*.yaml"):
            locale = yaml.safe_load(local_file(str(path.relative_to(app)), path.read_bytes()))
            self.assertEqual(set(locale["network"]), set(config["ports"]))
