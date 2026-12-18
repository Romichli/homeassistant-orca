"""Supervise the first real start of an Orca upgrade with one rollback attempt."""
import os
from pathlib import Path
import selectors
import signal
import socket
import subprocess
import sys
import tempfile
import time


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


def start(directory, port, args, timeout=180):
    target = Path(directory)
    previous = Path(directory + ".previous")
    command = [str(target / "bin/orca-ide"), *args]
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
        process = None

    if process is not None:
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

    print("[orca-ade] WARNING: Orca failed before readiness, restoring the previous server. "
          "The next app start will retry the pinned version.", flush=True)
    retire(target, previous)
    os.execv(command[0], command)


if __name__ == "__main__":
    sys.exit(start(sys.argv[1], int(sys.argv[2]), sys.argv[3:]))
