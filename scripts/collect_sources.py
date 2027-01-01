"""Collect exact Debian sources from signed Bookworm indexes into a fresh directory."""
import argparse
import concurrent.futures
import datetime
import email.utils
import hashlib
import json
import lzma
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

SUITES = ("bookworm", "bookworm-updates", "bookworm-security")
KEYRING = "/usr/share/keyrings/debian-archive-keyring.gpg"


def packages(inventory):
    result = set()
    for line in inventory.read_text().splitlines():
        binary, version, source, revision = line.split("\t")
        if not all((binary, version, source, revision)):
            raise ValueError("Incomplete package inventory")
        result.add((source, revision))
    if not result:
        raise ValueError("Empty package inventory")
    return result


def retry_after(header):
    value = header.decode("ascii", "replace").strip()
    if value.isdecimal():
        return int(value)
    try:
        return email.utils.parsedate_to_datetime(value).timestamp() - time.time()
    except (TypeError, ValueError, OverflowError):
        return 0


def fetch(url, path, digest=None, size=None, *, full_timeout=420):
    if (digest is None) != (size is None):
        raise ValueError("Provide both size and SHA-256 or neither")
    # Reconnect early on a slow mirror, then tolerate slower links. Each pair
    # bounds one attempt in seconds and sets the minimum sustained KiB/s.
    attempts = ((60, 512), (180, 64), (300, 16), (full_timeout, 16))
    # One retry budget for HTTP and transfer errors. curl --retry can truncate
    # partial downloads before we get a chance to resume them.
    curl = ["curl", "-q", "--proto", "=https", "-fsSL", "--connect-timeout", "15",
            "--speed-time", "20", "--write-out", "%header{retry-after}"]
    if size is not None:
        # Bookworm curl checks Content-Length, which may be absent or apply
        # only to the remaining range. Cap the entire file at the kernel too.
        curl = ["prlimit", "--core=0", f"--fsize={size}", "--", *curl, "--max-filesize", str(size)]
    resume = False
    for i, (limit, rate) in enumerate(attempts):
        offset = ["--continue-at", "-"] if resume else []
        try:
            subprocess.run([*curl, *offset, "--max-time", str(limit),
                            "--speed-limit", str(rate * 1024), url, "-o", str(path)],
                           check=True, stdout=subprocess.PIPE)
            break
        except subprocess.CalledProcessError as exc:
            if i + 1 == len(attempts) or exc.returncode in (23, 63, -signal.SIGXFSZ):
                raise
            delay = 2**i
            retry_http = exc.returncode == 22 and bool(exc.stdout)
            if retry_http:
                delay = max(delay, retry_after(exc.stdout))
                if delay > 120:  # Do not retry earlier than the server permits.
                    raise
            # Only reuse a partial, digest-pinned file from this download.
            # Always leave one full attempt for mirrors without range support.
            partial = exc.returncode in (18, 28, 52, 56, 92) or (resume and retry_http)
            resume = (size is not None and partial and i + 2 < len(attempts)
                      and path.is_file() and 0 < path.stat().st_size < size)
            time.sleep(delay)
    if digest is not None and (path.stat().st_size != size or sha256(path) != digest):
        raise ValueError(f"Incorrect size or SHA-256 for {path.name}")


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def field(text, key):
    value, = re.findall(rf"^{key}: (.+)$", text, re.M)
    return value


def descriptor_body(text):
    # The signed Debian index authenticates the complete .dsc download.
    # Only the control paragraph describes the package. The PGP signature
    # can have its own Version header identifying the signing software.
    if not text.startswith("-----BEGIN PGP SIGNED MESSAGE-----\n"):
        return text
    _, separator, signed = text.partition("\n\n")
    body, marker, signature = signed.partition("\n-----BEGIN PGP SIGNATURE-----\n")
    if not separator or not marker or not signature.rstrip().endswith("-----END PGP SIGNATURE-----"):
        raise ValueError("Incomplete signed source descriptor")
    return body


def file_table(text):
    files = {}
    for digest, size, name in re.findall(r"^ ([a-f0-9]{64}) +(\d+) (\S+)$", text, re.M):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+~-]*", name) or name in files:
            raise ValueError(f"Invalid source filename {name}")
        files[name] = {"sha256": digest, "size": int(size)}
    if not files:
        raise ValueError("Missing source checksums")
    return files


def index(suite, base, tmp, evidence):
    url = f"{base}/dists/{suite}"
    release = evidence / f"{suite}.InRelease"
    fetch(f"{url}/InRelease", release)
    subprocess.run(["gpgv", "--keyring", KEYRING, str(release)], check=True)
    text = release.read_text()
    if field(text, "Codename") != suite:
        raise ValueError("Unexpected index codename")
    if "\nValid-Until:" in text:
        expires = email.utils.parsedate_to_datetime(field(text, "Valid-Until"))
        if expires <= datetime.datetime.now(datetime.timezone.utc):
            raise ValueError(f"Expired {suite} index")
    elif suite != "bookworm":
        issued = email.utils.parsedate_to_datetime(field(text, "Date"))
        if datetime.datetime.now(datetime.timezone.utc) - issued > datetime.timedelta(days=7):
            raise ValueError(f"Stale {suite} index")
    (digest, size), = re.findall(r"^ +([a-f0-9]{64}) +(\d+) main/source/Sources.xz$", text, re.M)
    path = tmp / f"{suite}.xz"
    fetch(f"{url}/main/source/by-hash/SHA256/{digest}", path, digest, int(size))
    with lzma.open(path, "rt") as stream:
        lines = []
        for line in stream:
            if line.strip():
                lines.append(line)
            elif lines:
                yield "".join(lines)
                lines.clear()
        if lines:
            yield "".join(lines)


def resolve(needed, tmp, evidence):
    found = {}
    names = {name for name, _ in needed}
    for suite in SUITES:
        base = "https://deb.debian.org/debian" + ("-security" if suite.endswith("-security") else "")
        for stanza in index(suite, base, tmp, evidence):
            name = field(stanza, "Package")
            if name not in names:
                continue
            key = name, field(stanza, "Version")
            if key not in needed:
                continue
            directory = field(stanza, "Directory")
            if not re.fullmatch(r"pool/(?:updates/)?main/[a-z0-9]+/[a-z0-9][a-z0-9+.-]*", directory):
                raise ValueError("Invalid source pool path")
            files = file_table(stanza)
            if key in found and found[key]["files"] != files:
                raise ValueError(f"Conflicting source records for {key}")
            found[key] = dict(package=name, version=key[1], suite=suite,
                              url=f"{base}/{directory}", files=files)
    if needed - found.keys():
        raise ValueError(f"Exact Debian sources unavailable: {sorted(needed - found.keys())}")
    return [found[key] for key in sorted(found)]


def collect(records, out):
    jobs = {}
    for record in records:
        for name, attrs in record["files"].items():
            if name in jobs and jobs[name][1] != attrs:
                raise ValueError(f"Conflicting contents for {name}")
            jobs[name] = (record["url"] + "/" + name, attrs)

    def download(name):
        url, attrs = jobs[name]
        fetch(url, out / name, attrs["sha256"], attrs["size"])

    # Start the largest archives first so they overlap the many small files.
    order = sorted(jobs, key=lambda name: jobs[name][1]["size"], reverse=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        done, pending = concurrent.futures.wait(
            [pool.submit(download, name) for name in order],
            return_when=concurrent.futures.FIRST_EXCEPTION)
        for task in pending:
            task.cancel()
        for task in done:
            task.result()
    for record in records:
        files = record["files"]
        dsc, = [name for name in files if name.endswith(".dsc")]
        text = descriptor_body((out / dsc).read_text())
        if (field(text, "Source") != record["package"] or field(text, "Version") != record["version"]
                or file_table(text) != {k: v for k, v in files.items() if k != dsc}):
            raise ValueError(f"Source descriptor mismatch for {dsc}")
    print(f"Verified {len(records)} source versions and {len(jobs)} source files")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("inventories", type=Path, nargs="+")
    args = parser.parse_args()
    needed = set().union(*(packages(path) for path in args.inventories))
    args.output.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        records = resolve(needed, Path(tmp), args.output)
    collect(records, args.output)
    (args.output / "sources.json").write_text(json.dumps(records, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
