"""Orca launcher selection tests with no access to the user's profile."""
import json
import os
import struct
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from orca_ade.scripts import sync_agents


class AgentSelection(unittest.TestCase):
    def setUp(self):
        self.disabled = {"gemini"}
        self.changes = []

    def settings(self, directory, agent=None, enabled=None):
        if agent:
            self.changes.append((agent, enabled))
            if enabled:
                self.disabled.discard(agent)
            else:
                self.disabled.add(agent)
        return self.disabled.copy()

    def test_existing_installs_reselection_and_repeated_start(self):
        with patch.object(sync_agents, "launch_settings", self.settings):
            sync_agents.sync(None, {"pi", "codex"})
            self.assertEqual(self.disabled, {"gemini", "claude", "claude-agent-teams", "opencode", "dsh"})
            self.changes.clear()
            sync_agents.sync(None, {"pi", "codex"})
            self.assertEqual(self.changes, [])
            sync_agents.sync(None, {"pi", "codex", "claude"})
            self.assertCountEqual(self.changes, [("claude", True), ("claude-agent-teams", True)])
            self.assertEqual(self.disabled, {"gemini", "opencode", "dsh"})

    def test_empty_list_and_every_manifest_choice(self):
        manifest = yaml.safe_load((Path(sync_agents.__file__).parents[1] / "config.yaml").read_text())
        choices = manifest["schema"]["install_agents"][0]
        agents = set(choices.removeprefix("list(").removesuffix(")?").split("|"))
        self.assertEqual(set(sync_agents.LAUNCHERS.values()), agents)
        with patch.object(sync_agents, "launch_settings", self.settings):
            sync_agents.sync(None, set())
            self.assertEqual(self.disabled, agents | {"gemini", "claude-agent-teams"})
            sync_agents.sync(None, agents)
            self.assertEqual(self.disabled, {"gemini"})

    def test_verification_fails_when_server_ignores_changes(self):
        with patch.object(sync_agents, "launch_settings", return_value=set()):
            with self.assertRaises(ValueError):
                sync_agents.sync(None, {"pi"})

    def test_refuses_remote_or_redirected_transports(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sync_agents.socket, "socket") as connect:
            directory = Path(tmp)
            for kind, endpoint in [("websocket", "ws://localhost"), ("unix", "/elsewhere/socket")]:
                metadata = dict(transports=[dict(kind=kind, endpoint=endpoint)], pid=os.getpid())
                (directory / "orca-runtime.json").write_text(json.dumps(metadata))
                with self.assertRaises(ValueError):
                    sync_agents.launch_settings(directory)
            connect.assert_not_called()

    def test_checks_local_peer_before_sending_credentials(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sync_agents.socket, "socket") as connect:
            directory = Path(tmp)
            metadata = dict(transports=[dict(kind="unix", endpoint=str(directory / "orca.sock"))],
                            pid=42, authToken="fixture")
            (directory / "orca-runtime.json").write_text(json.dumps(metadata))
            client = connect.return_value.__enter__.return_value
            for pid, uid in [(43, os.getuid()), (42, os.getuid() + 1)]:
                client.getsockopt.return_value = struct.pack("3i", pid, uid, 0)
                with self.assertRaises(ValueError):
                    sync_agents.launch_settings(directory)
                client.sendall.assert_not_called()
