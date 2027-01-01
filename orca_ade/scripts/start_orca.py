"""Run the installed bundle directly, with one rollback attempt on upgrade."""
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import socket
import subprocess
import sys
import tempfile
import time


def bundle_command(target, args):
    # The serve CLI can re-exec a profile slot and grant the server update IPC
    # even without --supervise. Use the same Node launcher, without that owner.
    def regular(path):
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("Invalid bundle path")
        return path

    slot = target / "orcad"
    digest = regular(slot / ".runtime-node").read_text().strip()
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid Node marker")
    node = regular(target / "runtimes" / f"node-{digest}" / "bin/node")
    with node.open("rb") as binary:
        if hashlib.file_digest(binary, "sha256").hexdigest() != digest:
            raise ValueError("Node checksum mismatch")
    version = regular(slot / ".version").read_text().strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+\+[a-f0-9]+", version):
        raise ValueError("Invalid orcad version")
    app = json.loads(regular(slot / "out/package.json").read_text())["version"]
    if regular(target / ".orca-server-version").read_text().strip() != app:
        raise ValueError("Server version mismatch")
    return [str(node), str(regular(slot / "orcad.js")), *args], version


def launch(target, args):
    command, version = bundle_command(target, args)
    env = os.environ.copy()
    for name in ("ORCA_SERVE_SUPERVISOR_IPC", "ORCA_SERVE_SUPERVISOR_APP_ROOT",
                 "ORCA_SERVE_CANDIDATE_TXN", "ORCA_ORCAD_MANAGED_ACTIVATION_ROOT",
                 "ORCA_SERVE_RUNTIME", "ORCA_APP_EXECUTABLE", "NODE_CHANNEL_FD",
                 "BUN_OPTIONS", "BUN_BE_BUN"):
        env.pop(name, None)
    config = Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    profile = env.get("ORCA_USER_DATA_PATH") or config / "orca"
    env.update(ORCA_USER_DATA=os.path.abspath(profile), ORCA_VERSION=version,
               ORCA_SERVE_SUPERVISED="0")
    os.chdir(target / "orcad")
    os.execve(command[0], command, env)


def listening(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def retire(directory, replacement=None):
    # Keep both renames on the data volume. If power fails between them the
    # installer restores .previous. Never delete a partially active directory.
    with tempfile.TemporaryDirectory(prefix="orca-server.install.", dir=directory.parent) as tmp:
        displaced = Path(tmp) / "discard"
        directory.rename(displaced)
        if replacement is not None:
            try:
                replacement.rename(directory)
            except OSError:
                displaced.rename(directory)
                raise


def signal_group(process, signum):
    try:
        os.killpg(process.pid, signum)
    except ProcessLookupError:
        pass


def supervise_upgrade(directory, previous, port, args, timeout):
    """Return the final exit code, or None when the caller must restore the backup."""
    # Validate in the child so a broken bundle also goes through recovery.
    command = [sys.executable, "-I", __file__, "--launch", directory, *args]
    stopping = False
    confirmed = False

    def stop(signum, _frame):
        nonlocal stopping
        stopping = True
        signal_group(process, signum)

    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   start_new_session=True)
    except OSError:
        return None

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    deadline = time.monotonic() + timeout
    # Pairing links belong to the successful server only. Never spool them to disk.
    pending = bytearray()
    ready_at = None
    with process.stdout, selectors.DefaultSelector() as events:
        events.register(process.stdout, selectors.EVENT_READ)
        while True:
            if events.select(1.0 if confirmed else 0.25):
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    break
                if confirmed:
                    sys.stdout.buffer.write(chunk)
                    sys.stdout.buffer.flush()
                elif not stopping:
                    pending.extend(chunk)
                    if ready_at is None and b"Orca server ready" in pending:
                        ready_at = time.monotonic()
                    del pending[:-512 * 1024]
            if process.poll() is not None:
                break
            if confirmed or stopping:
                continue
            now = time.monotonic()
            if now >= deadline:
                break
            # Catch immediate exits following the ready message.
            if ready_at is None or now - ready_at < 1 or not listening(port):
                continue
            if process.poll() is None and not stopping:
                confirmed = True
                try:
                    retire(previous)
                except OSError:
                    print("[orca-ade] WARNING: could not clean up the previous server", flush=True)
                print("[orca-ade] Orca upgrade confirmed", flush=True)
                sys.stdout.buffer.write(pending)
                sys.stdout.buffer.flush()
                pending.clear()
    if confirmed or stopping:
        return process.wait()

    # Do not let a failed candidate or its terminal daemon keep the port.
    signal_group(process, signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    signal_group(process, signal.SIGKILL)
    process.wait()
    if stopping:
        return 0
    return None


def start(directory, port, args, timeout=180):
    target = Path(directory)
    previous = Path(directory + ".previous")
    if not previous.is_dir():
        launch(target, args)
    status = supervise_upgrade(directory, previous, port, args, timeout)
    if status is not None:
        return status

    print("[orca-ade] WARNING: Orca failed before readiness, restoring the previous server. "
          "The next app start will retry the pinned version.", flush=True)
    retire(target, previous)
    launch(target, args)


if __name__ == "__main__":
    try:
        if sys.argv[1] == "--launch":
            launch(Path(sys.argv[2]), sys.argv[3:])
        else:
            sys.exit(start(sys.argv[1], int(sys.argv[2]), sys.argv[3:]))
    except (OSError, ValueError, KeyError, TypeError):
        sys.exit("[orca-ade] Cannot validate or start the installed Orca bundle")
