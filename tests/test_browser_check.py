"""Exercise the browser check through a disposable Orca CLI."""
from pathlib import Path
import subprocess
import tempfile
import unittest


CHECK = Path(__file__).resolve().parents[1] / "orca_ade/scripts/browser_check.py"


class BrowserCheck(unittest.TestCase):
    def probe(self, mode):
        self.assertTrue(CHECK.is_file(), "Missing browser check")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli = root / "orca"
            cli.write_text('''#!/usr/bin/python3
import json, sys
from pathlib import Path
args = sys.argv[1:]
assert args[args.index("--environment")+1] == "local"
print("private diagnostics", file=sys.stderr)
if Path("denied").exists():
    print(json.dumps(dict(ok=False, error=dict(code="runtime_access_denied",
        data=dict(systemCode="EPERM"), message="private error"))))
    sys.exit(1)
if args[:2] == ["tab", "create"]:
    assert args[args.index("--worktree")+1] == "path:" + str(Path.cwd())
    assert args[args.index("--url")+1].startswith("data:text/html,")
    result = dict(browserPageId="test-page")
else:
    assert args[args.index("--page")+1] == "test-page"
    if args[0] == "snapshot":
        result = dict(refs={"e7": dict(role="button", name="Test")})
    elif args[0] == "click":
        assert args[args.index("--element")+1] == "@e7"
        Path("clicked").touch()
        result = {}
    elif args[0] == "get":
        result = dict(text="123" if Path("clicked").exists() and not Path("broken").exists() else "Test")
    elif args[:2] == ["tab", "close"]:
        Path("closed").touch()
        result = {}
    else:
        sys.exit(1)
print(json.dumps(dict(ok=True, result=result)))
''')
            cli.chmod(0o755)
            (root / mode).touch()
            script = root / "check"
            script.write_text(CHECK.read_text().replace("/usr/local/bin/orca", str(cli)))
            result = subprocess.run(["python3", "-I", script, "--debug"], cwd=root,
                                    text=True, capture_output=True)
            self.assertNotIn("private", result.stderr + result.stdout)
            self.assertEqual((root / "closed").exists(), mode != "denied")
            return result

    def test_reads_back_button_in_new_local_tab(self):
        result = self.probe("normal")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("123", result.stdout)

    def test_failed_click_is_detected_and_tab_closed(self):
        self.assertNotEqual(self.probe("broken").returncode, 0)

    def test_debug_identifies_sandbox_denial_without_leaking_cli_output(self):
        result = self.probe("denied")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("EPERM", result.stderr)
        self.assertIn("runtime_access_denied", result.stderr)
