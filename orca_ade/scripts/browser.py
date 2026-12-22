"""Install the optional verified Orca Electron package and run its private sidecar."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import struct
import stat
import subprocess
import sys
import tempfile
import time

HA = Path("/opt/orca-ha")
LAUNCHER = HA / "browser-launcher"
ENTRY = Path("/opt/Orca/orca-ide")
SERVER = Path("/data/orca-server")
PINS = Path("/orca-checksums.json")
CACHE = Path("/data/orca/.cache/orca-browser")
PROFILE = Path("/data/orca/.config/orca/browser-sidecar-profile")
RUNTIME = HA / "browser-runtime"
PACKAGE = RUNTIME / "desktop"
GUEST = RUNTIME / "guest"
READY = RUNTIME / "ready.json"
UID = 42719
MIB = 1024 ** 2


def private_parent(path):
    if path.resolve() != path:
        raise ValueError("Unexpected symbolic link")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_uid or path.stat().st_mode & 0o022:
        raise ValueError("Unsafe directory permissions")


def verified(path, digest):
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == digest


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate key")
    return dict(pairs)


def check_launchers():
    # Upstream discovers a native executable at any of these paths, even
    # without an explicit request. Match its script shim exclusion.
    for path in (Path.home() / ".local/bin/orca-ide", Path("/usr/local/bin/orca-ide"),
                 Path("/usr/bin/orca-ide"), ENTRY):
        if os.access(path, os.X_OK):
            if path.is_file():
                with path.open("rb") as f:
                    if f.read(2) == b"#!":
                        continue
            raise ValueError("Conflicting native Orca executable")


def prepare(version):
    if (SERVER / ".orca-server-version").read_text().strip() != version:
        raise ValueError("Server version mismatch")
    pins = json.loads(PINS.read_text(), object_pairs_hook=unique)
    arch = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
    digest = pins["browser"][arch]
    if pins["version"] != version or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Missing browser pins")
    check_launchers()
    private_parent(CACHE)
    private_parent(RUNTIME)
    archive = CACHE / "orca.deb"
    if not verified(archive, digest):
        if shutil.disk_usage(CACHE).free < 3200 * MIB:
            raise OSError("Insufficient download space")
        url = f"https://github.com/stablyai/orca/releases/download/v{version}/orca-ide_{version}_{arch}.deb"
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            new = Path(tmp) / "download"
            subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                            "--max-filesize", str(350 * MIB), "--connect-timeout", "15",
                            "--max-time", "120", "-o", new, url], check=True)
            if not verified(new, digest):
                raise ValueError("Browser checksum mismatch")
            new.replace(archive)
    if shutil.disk_usage(RUNTIME).free < 2900 * MIB:
        raise OSError("Insufficient extraction space")
    with tempfile.TemporaryDirectory(dir=RUNTIME) as tmp:
        subprocess.run(["dpkg-deb", "-x", archive, tmp], check=True)
        desktop = Path(tmp) / "opt/Orca"
        if not os.access(desktop / "orca-ide", os.X_OK):
            raise ValueError("Missing browser")
        desktop.rename(PACKAGE)
    RUNTIME.chmod(0o711)
    GUEST.mkdir(mode=0o700)
    os.chown(GUEST, UID, UID)
    private_parent(ENTRY.parent)
    ENTRY.symlink_to(LAUNCHER)


def reset():
    if ENTRY.is_symlink() and ENTRY.readlink() == LAUNCHER:
        ENTRY.unlink()
    metadata = PROFILE / "orca-runtime.json"
    if PROFILE.resolve() == PROFILE and metadata.is_symlink() and metadata.readlink() == READY:
        metadata.unlink()
    if RUNTIME.exists():
        private_parent(RUNTIME)
        shutil.rmtree(RUNTIME)


def publish_metadata(port):
    # Move the completed file out of reach of the browser before validating
    # it. orcad must never follow a link to a guest-controlled filename.
    source = GUEST / "orca-runtime.json"
    pending = RUNTIME / "pending.json"
    source.rename(pending)
    info = pending.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != UID or info.st_nlink != 1
            or info.st_size > 16384 or stat.S_IMODE(info.st_mode) != 0o600):
        raise ValueError("Unsafe metadata")
    os.chown(pending, 0, 0)
    # A previous writable descriptor would survive chown. A read lease
    # fails if a writer is still open, even in another process.
    with pending.open("rb") as source:
        fcntl.fcntl(source, fcntl.F_SETLEASE, fcntl.F_RDLCK)
        raw = source.read(16385)
    if len(raw) != info.st_size:
        raise ValueError("Metadata changed during startup")
    data = json.loads(raw, object_pairs_hook=unique)
    unix, web = sorted(data["transports"], key=lambda t: t["kind"])
    path = Path(unix["endpoint"])
    if (unix["kind"] != "unix" or path.parent != GUEST or path.is_symlink()
            or web["kind"] != "websocket" or web["endpoint"].rstrip("/") != f"ws://127.0.0.1:{port}"):
        raise ValueError("Unexpected browser transport")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(str(path))
        peer = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, uid, _ = struct.unpack("3i", peer)
        if uid != UID or pid != data["pid"]:
            raise ValueError("Unexpected browser process")
    pending.rename(READY)
    (PROFILE / "orca-runtime.json").symlink_to(READY)


def launch(port, profile):
    if (not port.isdecimal() or not 1024 <= int(port) <= 65535
            or profile != f"--user-data-dir={PROFILE}" or PROFILE.resolve() != PROFILE
            or PROFILE.stat().st_uid or stat.S_IMODE(PROFILE.stat().st_mode) != 0o700
            or SERVER.joinpath(".orca-server-version").read_text().strip()
            != json.loads(PINS.read_text(), object_pairs_hook=unique)["version"]):
        raise ValueError("Unexpected sidecar launch")
    # Chromium creates its own user namespace and needs its own /proc mappings.
    # No app mounts, system bus, agent variables or access to the parent profile.
    cmd = [
        "/usr/bin/setpriv", "--no-new-privs", "/usr/bin/bwrap", "--unshare-user",
        "--die-with-parent", "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--ro-bind", "/etc", "/etc", "--ro-bind", "/sys", "/sys",
        "--bind", "/proc", "/proc", "--ro-bind", "/proc/sys", "/proc/sys",
        "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", str(PACKAGE), "/opt/Orca",
        "--bind", str(GUEST), str(GUEST), "--chdir", str(GUEST),
        "/usr/bin/xvfb-run", "-a", "-s", "-screen 0 1280x800x24 -nolisten tcp -noreset",
        "/opt/Orca/orca-ide", "--serve", "--serve-port", port, "--serve-json",
        "--serve-no-pairing", "--ozone-platform=x11", f"--user-data-dir={GUEST}",
    ]
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": str(GUEST),
           "ORCA_ORCAD_SIDECAR": "1", "ORCA_BROWSER_SIDECAR_OWNER": "1", "NODE_CHANNEL_FD": "3"}
    with subprocess.Popen(cmd, cwd="/", user=UID, group=UID, extra_groups=(),
                          pass_fds=(3,), env=env) as child:
        os.close(3)
        try:
            deadline = time.monotonic() + 100
            while child.poll() is None and time.monotonic() < deadline:
                if (GUEST / "orca-runtime.json").is_file():
                    publish_metadata(port)
                    return child.wait()
                time.sleep(0.1)
            raise RuntimeError("Browser unavailable")
        finally:
            if child.poll() is None:
                child.kill()


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "launch":
        sys.exit(launch(*sys.argv[2:]))
    elif sys.argv[1] == "reset":
        reset()
        check_launchers()
    elif sys.argv[1] == "enable":
        prepare(sys.argv[2])
    else:
        sys.exit(2)
