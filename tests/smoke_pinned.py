"""Exercise the actual Node bundle with a separate, disposable client and profile."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPTS = Path("/opt/orca-ha/scripts")
sys.path.insert(0, str(SCRIPTS))
from sync_agents import request_local


def seed_alternative(profile, server):
    remote = profile / ".orca-remote"
    version = "0.1.0+111111111111"
    slot = remote / f"orcad-{version}"
    (slot / "out/cli").mkdir(parents=True)
    (remote / "runtimes").symlink_to(server / "runtimes")
    for name in ("orcad.js", "orcad-server.js", "daemon-entry.js", ".runtime-node"):
        (slot / name).symlink_to(server / "orcad" / name)
    (slot / ".version").write_text(version)
    (slot / ".install-complete").touch()
    (slot / "out/package.json").write_text('{"version":"99.0.0"}')
    (slot / "out/cli/index.js").write_text("process.exit(64)")
    active = remote / "orcad-active.json"
    active.write_text(json.dumps(dict(schemaVersion=1, active=version, activeAppVersion="99.0.0",
                                      previous=None, snapshot=None, activatedAt="2026-01-01T00:00:00Z")))
    pending = remote / "orcad-pending-activation.json"
    pending.write_text('{"schemaVersion":1,"candidateAppVersion":"99.1.0"}')
    return {path: path.read_bytes() for path in (active, pending, slot / "out/cli/index.js")}


def check_updater(profile, version):
    status = request_local(profile, "updater.getStatus")
    support = status["support"]
    assert status["appVersion"] == version
    assert support["automatic"] is False and support["reason"] == "manual-service-update-required"
    for method, params in (("check", {}), ("download", None), ("install", {})):
        try:
            request_local(profile, "updater." + method, params)
        except ValueError as exc:
            if str(exc) != "remote_update_manual_required":
                raise
        else:
            raise AssertionError(f"Unexpected updater.{method} access")
    assert request_local(profile, "updater.getStatus") == status


def exercise(server, version, home):
    profile = home / ".config/orca"
    client = home / "client"
    client.mkdir()
    markers = seed_alternative(profile, server)
    previous = server.with_suffix(".previous")
    port = "39476"
    cli = server / "bin/orca-ide"

    def remote(*args):
        # Never include pairing material or CLI diagnostics in test failures.
        try:
            result = subprocess.run([cli, *args], env=dict(os.environ, HOME=str(client)),
                                    capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Client {args[0]} timed out") from None
        if result.returncode:
            raise RuntimeError(f"Client {args[0]} failed")

    for phase in ("upgrade", "restart", "rollback"):
        print(f"Testing {version} {phase}", flush=True)
        if phase == "upgrade":
            shutil.copytree(server, previous, copy_function=os.link)
        if phase == "rollback":
            server.rename(previous)
            (server / "orcad").mkdir(parents=True)
            (server / "orcad/.runtime-node").write_text("broken")
        flags = ["--pairing-address", "127.0.0.1"] if phase == "upgrade" else ["--no-pairing"]
        cmd = [sys.executable, "-I", SCRIPTS / "start_orca.py", server, port,
               "--port", port, "--bind", "127.0.0.1", "--refuse-public", *flags]
        with tempfile.TemporaryFile() as output, subprocess.Popen(
                cmd, env=dict(os.environ, HOME=str(home)), stdout=output, stderr=subprocess.STDOUT) as process:
            try:
                for _ in range(600):
                    assert process.poll() is None, "Server exited before readiness"
                    log = os.pread(output.fileno(), 1024 * 1024, 0)
                    if b"Orca server ready" in log and (phase != "upgrade" or b"Pairing URL:" in log):
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Readiness timeout")
                assert not previous.exists()
                assert (b"Orca upgrade confirmed" in log) == (phase == "upgrade")
                assert (b"restoring the previous server" in log) == (phase == "rollback")
                check_updater(profile, version)
                if phase == "upgrade":
                    link = re.search(rb"orca://pair\?[^\s]+", log)
                    assert link, "No desktop pairing link"
                    remote("environment", "add", "--name", "fixture", "--pairing-code", link[0].decode())
                else:
                    assert b"Pairing URL:" not in log and b"disabled_by_operator" in log
                remote("status", "--environment", "fixture", "--json")
                assert all(path.read_bytes() == data for path, data in markers.items())
            finally:
                process.terminate()
                process.wait(timeout=20)
            assert process.returncode == 0
    print(f"{version} alternate slot ignored, updates refused and paired client reconnected")


if __name__ == "__main__":
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "server"
        version = os.environ["ORCA_DEFAULT_VERSION"]
        subprocess.run(["/install-orca.sh", version, target], check=True)
        exercise(target, version, Path(tmp))
