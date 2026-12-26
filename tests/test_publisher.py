"""Offline publication checks with synthetic installation and response data."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import yaml

from scripts import publisher as pub


class Publisher(unittest.TestCase):
    def setUp(self):
        self.env = dict(GITHUB_REPOSITORY=pub.REPO, GITHUB_REF="refs/heads/main",
                        GITHUB_WORKFLOW_REF=pub.WORKFLOW, GITHUB_EVENT_NAME="workflow_run",
                        GITHUB_REPOSITORY_ID="42", PUBLISH_ENV="production", GITHUB_JOB="publish",
                        PUBLISHER_CLIENT_ID="fixture", ACTIONS_ID_TOKEN_REQUEST_TOKEN="synthetic",
                        ACTIONS_ID_TOKEN_REQUEST_URL="https://test.actions.githubusercontent.com/issue?job=test")
        self.installation = dict(account=dict(login=pub.REPO.split("/")[0]), repository_selection="selected",
                                 suspended_at=None, id=7, permissions={"contents": "write", "metadata": "read"})
        self.grant = dict(token="synthetic", permissions={"contents": "write"}, repositories=[{"id": 42}])
        self.responses = [{"value": "fixture"}, self.installation, self.grant, None]
        self.request = self.enterContext(patch.object(pub, "request", side_effect=self.responses))
        self.run = self.enterContext(patch.object(pub.subprocess, "run"))
        self.run.return_value.stdout = b""

    def test_scoped_exchange_and_revocation_for_both_phases(self):
        for phase, script in (("sources", "create_release.sh"), ("catalog", "activate_release.sh")):
            self.request.reset_mock()
            self.request.side_effect = self.responses
            self.env["PUBLISH_ENV"] = "orca-patches" if phase == "catalog" else "production"
            pub.publish(phase, self.env)
            issuer, install, grant, revoke = [call.args for call in self.request.call_args_list]
            self.assertTrue(issuer[1].endswith("&audience=https%3A%2F%2Fgithub.com%2Flogin%2Foauth"))
            self.assertEqual(install[1], f"{pub.API}/repos/{pub.REPO}/installation?client_id=fixture")
            self.assertEqual(grant[0], "POST")
            self.assertEqual(grant[1], pub.API + "/app/installations/7/access_tokens?client_id=fixture")
            self.assertEqual(grant[3], {"repository_ids": [42], "permissions": {"contents": "write"}})
            self.assertEqual(revoke[:2], ("DELETE", pub.API + "/installation/token"))
            self.assertEqual(self.run.call_args.args[0], ["bash", "scripts/" + script])
            child = self.run.call_args.kwargs
            self.assertFalse(any(k.startswith("ACTIONS_ID_TOKEN_") for k in child["env"]))
            self.assertEqual(child["stdout"], subprocess.PIPE)
            self.assertEqual(child["stderr"], subprocess.DEVNULL)

    def test_manual_compatibility_requires_production_and_no_client(self):
        self.env.update(GITHUB_JOB="manual", GH_TOKEN="synthetic", PUBLISHER_CLIENT_ID="")
        pub.publish("sources", self.env)
        self.run.assert_called_once()
        for change in (dict(PUBLISH_ENV="orca-patches"), dict(PUBLISHER_CLIENT_ID="fixture"), dict(GH_TOKEN="")):
            with self.assertRaises(ValueError):
                pub.publish("catalog", {**self.env, **change})
        self.request.assert_not_called()

    def test_no_exchange_for_wrong_context(self):
        for change in (dict(GITHUB_REF="refs/heads/feature"), dict(GITHUB_EVENT_NAME="push"),
                       dict(GITHUB_JOB="review"), dict(PUBLISHER_CLIENT_ID=""), dict(PUBLISH_ENV="other"),
                       dict(GITHUB_WORKFLOW_REF="different"), dict(GITHUB_REPOSITORY="fixture/fork"),
                       dict(ACTIONS_ID_TOKEN_REQUEST_URL="https://unrelated.invalid/request?job=test")):
            with self.assertRaises(ValueError):
                pub.publish("sources", {**self.env, **change})
        self.request.assert_not_called()
        self.run.assert_not_called()

    def test_wrong_installation_never_issues_a_grant(self):
        for change in (dict(account=dict(login="other")), dict(repository_selection="all"),
                       dict(suspended_at="today"), dict(permissions={"contents": "write", "workflows": "write"})):
            self.request.side_effect = [self.responses[0], {**self.installation, **change}]
            with self.assertRaises(ValueError):
                pub.publish("catalog", self.env)
            self.assertEqual(self.request.call_args.args[0], "GET")
        self.run.assert_not_called()

    def test_revoke_unexpected_grants_and_failed_writes(self):
        for change in (dict(repositories=[]), dict(repositories=[{"id": 42}, {"id": 43}]),
                       dict(permissions={"contents": "read"}), dict(permissions={"contents": "write", "issues": "write"})):
            self.request.side_effect = self.responses[:2] + [{**self.grant, **change}, None]
            with self.assertRaises(ValueError):
                pub.publish("catalog", self.env)
            self.assertEqual(self.request.call_args.args[0], "DELETE")
        self.run.assert_not_called()
        self.request.side_effect = self.responses
        self.run.side_effect = subprocess.CalledProcessError(1, "fixture")
        with self.assertRaises(subprocess.CalledProcessError):
            pub.publish("sources", self.env)
        self.assertEqual(self.request.call_args.args[0], "DELETE")

    def test_provider_errors_never_fall_back_or_print_claims(self):
        self.request.side_effect = RuntimeError("synthetic private data")
        with patch.dict(pub.os.environ, self.env, clear=True), redirect_stdout(StringIO()) as out, \
                redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit) as failure:
            pub.main("sources")
        self.run.assert_not_called()
        self.assertNotIn("synthetic", str(failure.exception))
        self.assertEqual(out.getvalue() + err.getvalue(), "")

    def test_revocation_failure_is_visible_and_redirects_are_denied(self):
        self.request.side_effect = self.responses[:3] + [RuntimeError("fixture")]
        with self.assertRaises(RuntimeError):
            pub.publish("catalog", self.env)
        self.run.assert_called_once()
        self.assertIsNone(pub.NoRedirect().redirect_request())

    def test_cleanup_warning_is_relayed_without_raw_output(self):
        self.run.return_value.stdout = b"::warning::synthetic private data"
        with redirect_stdout(StringIO()) as out:
            pub.publish("catalog", self.env)
        self.assertIn("::warning::", out.getvalue())
        self.assertNotIn("synthetic", out.getvalue())

    def test_no_unrecognized_operation(self):
        with self.assertRaises(KeyError):
            pub.publish("unrecognized", self.env)
        self.request.assert_not_called()
        self.run.assert_not_called()

    def test_only_the_protected_publisher_can_request_oidc(self):
        grants = []
        root = Path(__file__).resolve().parents[1]
        for workflow in (root / ".github/workflows").glob("*.yaml"):
            data = yaml.safe_load(workflow.read_text())
            self.assertNotIn("id-token", data["permissions"])
            for job, spec in data["jobs"].items():
                if "id-token" in spec.get("permissions", {}):
                    grants.append((workflow.name, job))
        self.assertEqual(grants, [("publish-image.yaml", "publish")])
