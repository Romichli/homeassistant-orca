"""Reject unsafe release metadata without displaying records, paths or values."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import unquote

from scripts import collect_sources

# Hash only package attribution fields. Changing legal notices requires review.
CONTACTS = {
    "amd64": "d1b80900734e379285fece2f4c0dfaafa289d8fb2097239e38bfd525ab3e027e",
    "arm64": "5b8ad1a7a095f2619ff2c2b23aa25c40c425a546699dcf2ee5af0fda21079424",
}
REVIEWED = {
    "orca_ade/icon.png": "b638467bed09f18ef560e516296273bdb262b33d0e1df4f75de1134dc97fc7dd",
    "orca_ade/logo.png": "0421ad767a8877d20fd8465502e7e583ad0ce91f2e6b91197fa07266662fcd04",
    "orca_ade/licenses/javascript-notices.txt": "960b11ee260f1c3182dd277be325b9febc28a2aa77788fb25365e0a4fbda8a21",
}
EMAIL = re.compile(r"(?<![\w.+%-])[\w.+%-]{1,90}@[\w.-]{1,128}\.[a-z]{2,30}\b", re.I)
SENSITIVE = re.compile(
    r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY|AGE-SECRET-KEY-1[0-9A-Z]{30}|"
    r"github_pat_[A-Za-z0-9_]{20}|gh[pousr]_[A-Za-z0-9]{20}|"
    r"https?://[^/\s:]{1,100}:[^/\s]{1,150}@|\bBearer\s+[A-Za-z0-9._-]{20}"
)
META = re.compile(r"(?i)github_event_payload|github_runner_tracking_id|github_triggering_actor")
LIMIT = 64 * 1024 * 1024


def check(ok):
    if not ok:
        raise ValueError("Unsafe or unexpected release material")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def text(value, metadata=True):
    for _ in range(2):
        value = unquote(value)
    check(not SENSITIVE.search(value) and "\x00" not in value)
    if metadata:
        check(not META.search(value))
    for address in EMAIL.findall(value):
        check(address == "git@github.com" or address.endswith("@homeassistant.local"))


def obj(pairs):
    check(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def parse(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=obj)


def scan(data):
    # Decode JSON escapes before checking. Never include a match in an exception.
    text(json.dumps(data, ensure_ascii=False))


def spdx(doc, arch):
    check(doc["packages"])
    rows = []
    for package in doc["packages"]:
        for key in ("supplier", "originator"):
            if "@" in package.get(key, ""):
                rows.append((package["name"], key, package.pop(key)))
    check(digest(json.dumps(sorted(set(rows))).encode()) == CONTACTS[arch])
    # Two reviewed Debian catalog and service paths resemble addresses.
    for entry in doc.get("files", []):
        if digest(entry["fileName"].encode()) in {
            "bcdd9cfc634a254dc9a0eba1ac82918c9346687bcdc68149feed3f2e68e41be4",
            "e545d2b8b9d48ecf3e14dfa04e2f659d5a2141e9c40752e0ae3c30e7699d2ab4",
        }:
            del entry["fileName"]
    scan(doc)


def members(tar):
    result = {}
    seen = set()
    for entry in tar:
        name = entry.name
        text(name)
        scan([entry.uname, entry.gname, entry.linkname, entry.pax_headers])
        check(name not in seen and not name.startswith("/") and "\\" not in name
              and not {"", ".", ".."}.intersection(name.split("/")))
        seen.add(name)
        check(entry.isdir() or entry.isreg())
        if entry.isreg():
            result[name] = entry
    scan(tar.pax_headers)
    return result


def read(tar, entry):
    check(0 <= entry.size <= LIMIT)
    data = tar.extractfile(entry).read()
    check(len(data) == entry.size)
    return data


def image(path, arch, commit):
    with tarfile.open(path, "r:") as tar:
        files = members(tar)

        def metadata(name):
            raw = read(tar, files.pop(name))
            doc = parse(raw)
            scan(doc)
            return doc

        def blob(desc, statement=False):
            check(re.fullmatch("sha256:[a-f0-9]{64}", desc["digest"]))
            name = "blobs/sha256/" + desc["digest"][7:]
            raw = read(tar, files.pop(name))
            check(len(raw) == desc["size"] and digest(raw) == desc["digest"][7:])
            data = parse(raw)
            if not statement:
                scan(data)
            return data

        metadata("oci-layout")
        if "manifest.json" in files:
            metadata("manifest.json")
        root, = metadata("index.json")["manifests"]
        descriptors = blob(root)["manifests"]
        native, = [d for d in descriptors if d["platform"]["architecture"] == arch]
        att, = [d for d in descriptors if d != native]
        check(att["annotations"]["vnd.docker.reference.digest"] == native["digest"])
        manifest = blob(native)
        config = blob(manifest["config"])
        labels = config["config"]["Labels"]
        check(config["architecture"] == arch and labels["org.opencontainers.image.revision"] == commit)
        check(labels["org.opencontainers.image.source"] == "https://github.com/Romichli/homeassistant-orca")
        # Image filesystem layers are handled by the separate inventory checks.
        layers = set()
        for layer in manifest["layers"]:
            check(re.fullmatch("sha256:[a-f0-9]{64}", layer["digest"]))
            check(layer["mediaType"].startswith("application/vnd.oci.image.layer.v1.tar"))
            name = "blobs/sha256/" + layer["digest"][7:]
            check(files[name].size == layer["size"])
            layers.add(name)
        attest = blob(att)
        blob(attest["config"])
        kinds = set()
        for desc in attest["layers"]:
            check(desc["mediaType"] == "application/vnd.in-toto+json")
            statement = blob(desc, statement=True)
            kind = statement["predicateType"]
            check(kind not in kinds and kind == desc["annotations"]["in-toto.io/predicate-type"])
            check(any(x["digest"].get("sha256") == native["digest"][7:] for x in statement["subject"]))
            kinds.add(kind)
            if kind == "https://spdx.dev/Document":
                spdx(statement["predicate"], arch)
            else:
                check(kind == "https://slsa.dev/provenance/v1")
                pred = statement["predicate"]
                check(pred["buildDefinition"]["buildType"] and pred["runDetails"]["builder"])
            scan(statement)
        check(len(kinds) == 2 and files.keys() == layers)


def materials(data, commit):
    # Compare every file against the selected commit. Git tar headers vary by Git version.
    expected = subprocess.check_output(["git", "-c", f"safe.directory={Path.cwd()}", "archive",
                                        "--format=tar", commit, "orca_ade", "scripts"],
                                       stderr=subprocess.DEVNULL)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar, \
            tarfile.open(fileobj=io.BytesIO(expected), mode="r:") as ref:
        files, source = members(tar), members(ref)
        check(files.keys() == source.keys() and tar.pax_headers == ref.pax_headers)
        for name, entry in files.items():
            raw = read(tar, entry)
            check(raw == read(ref, source[name]))
            if name in REVIEWED:
                check(digest(raw) == REVIEWED[name])
            else:
                text(raw.decode("utf-8"), metadata=False)


def report(name, data, arch):
    if name == "sbom.spdx.json":
        spdx(parse(data), arch)
    elif name == "debian.tsv":
        text(data.decode("utf-8"))
    else:
        scan(parse(data))


def sources(path, commit, *, revalidate):
    with tarfile.open(path, "r:") as tar:
        files = members(tar)
        materials(read(tar, files.pop("build-materials.tar")), commit)
        needed = set()
        for arch in CONTACTS:
            for name in ("debian.tsv", "inventory.json", "sbom.spdx.json", "image.json"):
                data = read(tar, files.pop(f"review-{arch}/{name}"))
                report(name, data, arch)
                if name == "debian.tsv":
                    for line in data.decode().splitlines():
                        _, _, package, version = line.split("\t")
                        needed.add((package, version))
        records = parse(read(tar, files.pop("debian/sources.json")))
        scan(records)
        check(needed and {(r["package"], r["version"]) for r in records} == needed)
        # Preparation just verified the signed indexes. Re-resolve independently
        # on trusted main before allowing third-party packages through publication.
        if revalidate:
            with tempfile.TemporaryDirectory() as work:
                tmp = Path(work)
                verified = collect_sources.resolve(needed, tmp, tmp)
                check([(r["package"], r["version"], r["files"]) for r in records] ==
                      [(r["package"], r["version"], r["files"]) for r in verified])
        for suite in collect_sources.SUITES:
            signed = read(tar, files.pop(f"debian/{suite}.InRelease"))
            if revalidate:
                subprocess.run(["gpgv", "--keyring", collect_sources.KEYRING, "-"], input=signed,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        for name, attributes in {k: v for r in records for k, v in r["files"].items()}.items():
            entry = files.pop("debian/" + name)
            check(entry.size == attributes["size"])
            with tar.extractfile(entry) as stream:
                check(hashlib.file_digest(stream, "sha256").hexdigest() == attributes["sha256"])
        check(not files)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("image", "sources", "publish", "notes", "report"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--arch", choices=CONTACTS)
    parser.add_argument("--commit")
    args = parser.parse_args()
    if args.kind == "notes":
        text(args.path.read_text())
    elif args.kind == "report":
        for name in ("image.json", "inventory.json", "debian.tsv", "sbom.spdx.json"):
            report(name, (args.path / name).read_bytes(), args.arch)
    else:
        check(re.fullmatch("[0-9a-f]{40}", args.commit))
        if args.kind == "image":
            image(args.path, args.arch, args.commit)
            print(f"Verified {args.arch} OCI metadata, SLSA provenance and SPDX subjects")
        else:
            sources(args.path, args.commit, revalidate=args.kind == "publish")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Fixed source locations help diagnose CI failures without printing input data.
        trace = exc.__traceback__
        lines = []
        while trace:
            if trace.tb_frame.f_code.co_filename == __file__:
                lines.append(str(trace.tb_lineno))
            trace = trace.tb_next
        sys.exit("Release privacy check failed at lines " + ", ".join(lines) + ". Inspect inputs privately.")
