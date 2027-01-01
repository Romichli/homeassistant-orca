"""Bind approval to immutable GitHub artifacts without extracting arbitrary paths."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import zipfile


def approved_files(metadata, run, sha):
    expected = {"distribution", "review-amd64", "review-arm64"}
    artifacts = metadata["artifacts"]
    if metadata["total_count"] != 3 or len(artifacts) != 3 or {a["name"] for a in artifacts} != expected:
        raise ValueError("Expected three release artifacts")
    files = {}
    for a in artifacts:
        origin = a["workflow_run"]
        if (a["expired"] or str(origin["id"]) != run or origin["head_sha"] != sha
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", a["digest"])):
            raise ValueError("Expired or unrelated release artifact")
        files[a["name"]] = (int(a["id"]), a["digest"])
    if len({item[0] for item in files.values()}) != len(expected):
        raise ValueError("Reused release artifact ID")
    return files


def download(repo, path, artifact, digest, names):
    path.mkdir(parents=True)
    archive = path / "artifact.zip"
    with archive.open("wb") as stream:
        subprocess.run(["gh", "api", f"repos/{repo}/actions/artifacts/{artifact}/zip"],
                       stdout=stream, check=True)
    with archive.open("rb") as stream:
        if "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Artifact digest mismatch")
    with zipfile.ZipFile(archive) as source:
        for name in names:
            if source.namelist().count(name) != 1:
                raise ValueError("Missing or duplicate artifact member")
            limit = 65536 if name == "review.json" else 2 * 1024**3
            if not 0 < source.getinfo(name).file_size <= limit:
                raise ValueError("Invalid artifact member size")
            with source.open(name) as src, (path / name).open("xb") as dest:
                shutil.copyfileobj(src, dest)
    archive.unlink()


def main():
    tmp = Path(os.environ["RUNNER_TEMP"])
    repo, run = os.environ["GITHUB_REPOSITORY"], os.environ["REVIEW_RUN"]
    meta = json.loads((tmp / "run.json").read_text())
    files = approved_files(json.loads((tmp / "artifacts.json").read_text()), run, meta["head_sha"])
    fingerprint = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    publish = bool(os.environ.get("EXPECTED_CANDIDATE"))
    if publish and fingerprint != os.environ["EXPECTED_ARTIFACTS"]:
        raise ValueError("Artifacts changed while waiting for approval")
    base = tmp / "approved"
    members = {"distribution": ["review.json"]}
    if publish:
        # The approved IDs and digests above fix all three downloads. Only
        # two ZIPs can be in flight, each in a separate directory.
        members["distribution"].append("sources.tar.age")
        for arch in ("amd64", "arm64"):
            members["review-" + arch] = ["candidate.tar.age"]

    def retrieve(name):
        download(repo, base / name, *files[name], members[name])

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(retrieve, members))
    review = json.loads((base / "distribution/review.json").read_text())
    if (review["sealed"] is not True or review["run"] != run
            or set(review["images"]) != {"amd64", "arm64"}):
        raise ValueError("Expected a complete sealed preparation")
    for arch, image in review["images"].items():
        if (image["arch"] != arch or image["commit"] != review["commit"]
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", image["image"])):
            raise ValueError("Invalid image report")
    if not publish:
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"artifacts={fingerprint}", file=out)


if __name__ == "__main__":
    main()
