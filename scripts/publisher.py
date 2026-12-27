"""Run one verified publication phase with an ephemeral, repository-scoped identity."""
from contextlib import contextmanager
import json
import os
import re
import subprocess
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

REPO = "Romichli/homeassistant-orca"
API = "https://api.github.com"
WORKFLOW = f"{REPO}/.github/workflows/publish-image.yaml@refs/heads/main"
PHASES = {"sources": "scripts/create_release.sh", "catalog": "scripts/activate_release.sh"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(method, url, credential, body=None):
    if not credential:
        raise ValueError("Missing credential")
    headers = {"Authorization": f"Bearer {credential}", "Accept": "application/vnd.github+json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    req = Request(url, data=data, headers=headers, method=method)
    with build_opener(NoRedirect()).open(req, timeout=30) as response:
        if response.status != {"GET": 200, "POST": 201, "DELETE": 204}[method]:
            raise ValueError("Unexpected response")
        if method != "DELETE":
            return json.load(response)


def narrow(permissions):
    return permissions in ({"contents": "write"}, {"contents": "write", "metadata": "read"})


@contextmanager
def credentials(env):
    client = env.get("PUBLISHER_CLIENT_ID", "")
    if (env["GITHUB_REPOSITORY"] != REPO or env["GITHUB_REF"] != "refs/heads/main"
            or env["GITHUB_WORKFLOW_REF"] != WORKFLOW or env["GITHUB_EVENT_NAME"] != "workflow_run"
            or env["PUBLISH_ENV"] not in ("production", "orca-patches")):
        raise ValueError("Untrusted publication context")
    if env["GITHUB_JOB"] == "manual" and not client and env["PUBLISH_ENV"] == "production":
        if not env.get("GH_TOKEN"):
            raise ValueError("Missing manual authorization")
        yield env["GH_TOKEN"]
        return
    if env["GITHUB_JOB"] != "publish" or not re.fullmatch(r"[a-zA-Z0-9._-]+", client):
        raise ValueError("Missing publisher configuration")

    # Use the documented exchange directly. Never print claims or response bodies.
    issuer = env["ACTIONS_ID_TOKEN_REQUEST_URL"]
    parts = urlsplit(issuer)
    if (parts.scheme != "https" or not parts.hostname or not parts.hostname.endswith(".actions.githubusercontent.com")
            or parts.username or parts.fragment or not parts.query):
        raise ValueError("Unexpected issuer")
    audience = urlencode({"audience": "https://github.com/login/oauth"})
    assertion = request("GET", f"{issuer}&{audience}", env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])["value"]
    query = urlencode({"client_id": client})
    installation = request("GET", f"{API}/repos/{REPO}/installation?{query}", assertion)
    if (installation["account"]["login"] != REPO.split("/")[0]
            or installation["repository_selection"] != "selected" or installation["suspended_at"] is not None
            or not narrow(installation["permissions"])):
        raise ValueError("Unexpected installation scope")
    repo_id = int(env["GITHUB_REPOSITORY_ID"])
    url = f"{API}/app/installations/{int(installation['id'])}/access_tokens?{query}"
    result = request("POST", url, assertion,
                     {"repository_ids": [repo_id], "permissions": {"contents": "write"}})
    token = result["token"]
    try:
        if not token or not narrow(result["permissions"]) or [r["id"] for r in result["repositories"]] != [repo_id]:
            raise ValueError("Unexpected grant")
        yield token
    finally:
        request("DELETE", f"{API}/installation/token", token)


def publish(phase, env):
    script = PHASES[phase]
    child = {k: v for k, v in env.items() if not k.startswith("ACTIONS_ID_TOKEN_") and k != "IDENTITY"}
    # Git asks the CLI in memory. Do not retain checkout credentials or edit Git configuration.
    child.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="credential.helper", GIT_CONFIG_VALUE_0="",
                 GIT_CONFIG_KEY_1="credential.https://github.com.helper",
                 GIT_CONFIG_VALUE_1="!gh auth git-credential", GH_PROMPT_DISABLED="1")
    with credentials(env) as token:
        child["GH_TOKEN"] = token
        result = subprocess.run(["bash", script], env=child, check=True,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if phase == "catalog" and b"::warning::" in result.stdout:
            print("::warning::Check release refs and candidate cleanup before deleting any branch.")


def main(phase):
    try:
        publish(phase, os.environ)
    except Exception:
        # Even a failed exchange may include identity claims in the provider response.
        sys.exit("Publication failed. Check identity scope, release state and protected refs before retrying.")


if __name__ == "__main__":
    main(sys.argv[1])
