#!/usr/bin/python3 -I
"""Check an Orca-managed tab without accessing existing page content."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

URL = 'data:text/html,<button onclick="this.textContent=123">Test</button>'
HINTS = {
    "runtime_access_denied": "Local socket blocked. Request approval for this command.",
    "browser_unavailable": "Check the browser option and app startup log.",
    "selector_not_found": "Run from the root of a registered Orca workspace.",
    "browser_host_unavailable": "Check which client hosts this workspace's browser.",
}


def check(debug):
    def call(*args):
        if debug:
            print(f"Running orca {args[0]}", file=sys.stderr)
        proc = subprocess.run(["/usr/local/bin/orca", *args, "--environment", "local", "--json"],
                              capture_output=True, timeout=30)
        reply = json.loads(proc.stdout)
        if proc.returncode or reply.get("ok") is not True:
            # Raw CLI messages can include private page URLs and pairing information.
            error = reply.get("error") or {}
            code = error.get("code")
            hint = HINTS.get(code, "Check the local Orca server and browser status.")
            if debug:
                if code in HINTS:
                    print(code, file=sys.stderr)
                system = (error.get("data") or {}).get("systemCode")
                if system in ("EPERM", "EACCES", "ENOENT", "ECONNREFUSED"):
                    print(system, file=sys.stderr)
            raise RuntimeError(hint)
        return reply["result"]

    page = call("tab", "create", "--worktree", f"path:{Path.cwd()}", "--url", URL)["browserPageId"]
    if not isinstance(page, str) or not page or page.startswith("-"):
        raise RuntimeError("Missing test tab ID.")
    try:
        refs = call("snapshot", "--interactive", "--page", page)["refs"]
        button = next((key for key, ref in refs.items()
                       if ref.get("role") == "button" and ref.get("name") == "Test"), None)
        if not button:
            raise RuntimeError("Test button missing.")
        call("click", "--page", page, "--element", f"@{button}", "--expect-url", URL)
        if call("get", "--page", page, "--what", "text", "--selector", "button")["text"] != "123":
            raise RuntimeError("The test button did not change.")
    finally:
        call("tab", "close", "--page", page)
    print("Orca browser passed. Button changed from Test to 123.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--debug", action="store_true", help="Show steps and known local errors")
    try:
        check(parser.parse_args().debug)
    except RuntimeError as error:
        sys.exit(str(error))
    except subprocess.TimeoutExpired:
        sys.exit("Orca CLI timed out.")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        sys.exit("Cannot read a valid response from the local Orca CLI.")
