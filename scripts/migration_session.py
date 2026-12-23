"""One read-only hosted inspector. No plaintext identity leaves this runner."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from scripts import inspect_session, review_artifacts
from scripts.check_release_privacy import check, parse, digest

PROJECT = "Romichli/homeassistant-orca"
BASE = "repos/" + PROJECT
PIN = "07624638453020b9e70a06ce23739aaec6af104148c7b3ddb603e8d815a6b5f0"
BRANCH = "release-candidate/" + inspect_session.VERSION


def cmd(*args, data=b"", auth=False):
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ["HOME"]}
    if auth:
        env["GH_TOKEN"] = os.environ["GH_TOKEN"]
    return subprocess.run(args, input=data, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=env).stdout


def api(path):
    return parse(cmd("gh", "api", BASE + path, auth=True))


def begin(keyfile):
    # No shell expansion, network, token or output from the key generator.
    check(cmd("findmnt", "-n", "-o", "FSTYPE", "--target", "/dev/shm").strip() == b"tmpfs")
    raw = cmd("sudo", "-n", "unshare", "--net", "--", "/usr/bin/python3", "-I", "-c", """
import os, socket, subprocess, sys
if (os.readlink('/proc/self/ns/net') == sys.argv[1] or
        [name for _, name in socket.if_nameindex()] != ['lo'] or 'GH_TOKEN' in os.environ):
    raise SystemExit(1)
v = subprocess.check_output(['/usr/bin/age-keygen', '--version']).strip().lstrip(b'v')
args = ['-pq=false'] if v.startswith(b'1.4.') else []
os.execv('/usr/bin/age-keygen', ['age-keygen'] + args)
""", os.readlink("/proc/self/ns/net"))
    keys = [line for line in raw.splitlines() if not line.startswith(b"#") and line]
    check(len(keys) == 1 and re.fullmatch(rb"AGE-SECRET-KEY-1[A-Z0-9]{58}", keys[0]))
    with keyfile.open("xb") as target:
        target.write(keys[0] + b"\n")
    check(keyfile.stat().st_mode & 0o777 == 0o600)
    public = cmd("age-keygen", "-y", data=keyfile.read_bytes()).decode().strip()
    check(re.fullmatch(r"age1[a-z0-9]{58}", public))
    return public


def candidate_diff(main, candidate):
    check(re.fullmatch("[0-9a-f]{40}", candidate))
    check(cmd("git", "show", "-s", "--format=%P", candidate).decode().strip() == main)
    diff = cmd("git", "diff", "--no-color", "--no-ext-diff", "--binary", "--full-index", main, candidate)
    check(digest(diff) == DIFF)


def validate_preparation(run, candidate):
    check(run["head_sha"] == candidate and run["head_branch"] == BRANCH
          and run["head_repository"]["full_name"] == PROJECT and run["event"] == "push"
          and run["actor"]["id"] == 13900396 and run["run_attempt"] == 1
          and run["path"] == ".github/workflows/prepare-image.yaml")


def preparation(candidate, main):
    for _ in range(150):
        check(api("/git/ref/heads/main")["object"]["sha"] == main)
        matches = api("/actions/workflows/prepare-image.yaml/runs?head_sha=" + candidate + "&event=push")
        if matches["total_count"]:
            run, = matches["workflow_runs"]
            validate_preparation(run, candidate)
            if run["status"] == "completed":
                check(run["conclusion"] == "success")
                return str(run["id"])
        time.sleep(20)
    raise ValueError()


def archives(root, run, candidate, identity):
    files = review_artifacts.approved_files(api("/actions/runs/" + run + "/artifacts"), run, candidate)
    for name in ("distribution", "review-amd64", "review-arm64"):
        folder = root / name
        source = name == "distribution"
        archive = "sources.tar.age" if source else "candidate.tar.age"
        members = [archive, "review.json"] if source else [archive]
        review_artifacts.download(PROJECT, folder, *files[name], members)
        dest = "sources.tar" if source else name.split("-")[1] + ".tar"
        check(not (root / dest).exists())
        cmd("age", "-d", "-i", "-", "-o", str(root / dest), str(folder / archive), data=identity)
    raw = (root / "distribution/review.json").read_bytes()
    review = parse(raw)
    check(review["run"] == run)
    stats = inspect_session.inspect(root, review, candidate)
    return dict(preparation=run, review=digest(raw), stats=stats,
                artifacts=digest(json.dumps(files, sort_keys=True).encode()))


def finish(root, main, candidate, identity, public_key):
    run = preparation(candidate, main)
    check(api("/git/ref/heads/" + BRANCH)["object"]["sha"] == candidate)
    cmd("git", "fetch", "--no-tags", "https://github.com/" + PROJECT + ".git", "refs/heads/" + BRANCH)
    check(cmd("git", "rev-parse", "FETCH_HEAD").decode().strip() == candidate)
    candidate_diff(main, candidate)
    result = archives(root, run, candidate, identity)
    check(api("/git/ref/heads/main")["object"]["sha"] == main)
    check(api("/git/ref/heads/" + BRANCH)["object"]["sha"] == candidate)
    encrypted = seal(identity, public_key)
    result["envelope_sha256"] = digest(encrypted)
    return result, base64.b64encode(encrypted).decode("ascii")


def seal(identity, public_key):
    from nacl.public import PublicKey, SealedBox
    encrypted = SealedBox(PublicKey(public_key)).encrypt(identity.strip())
    check(len(encrypted) == 122)
    return encrypted


def rehearse():
    # The PR job has no environment, no handoff, no token and no artifact upload.
    import tempfile
    from nacl.public import PrivateKey, SealedBox
    with tempfile.TemporaryDirectory(dir="/dev/shm") as directory:
        root = Path(directory)
        recipient = begin(root / "identity")
        key = PrivateKey.generate()
        box = seal((root / "identity").read_bytes(), bytes(key.public_key))
        (root / "identity").unlink()
        restored = SealedBox(key).decrypt(box)
        sample = b"disposable migration rehearsal"
        path = root / "sample.age"
        cmd("age", "-r", recipient, "-o", str(path), data=sample)
        args = ("age", "-d", "-i", "-", str(path))
        check(cmd(*args, data=restored + b"\n") == sample)
        path.write_bytes(path.read_bytes()[:-1])
        try:
            cmd(*args, data=restored + b"\n")
        except subprocess.CalledProcessError:
            print("Isolated generation, disposable handoff and corruption rejection passed.")
            return
        raise ValueError()


# Full-index Git diff of just the manifest and changelog approved for 1.4.320-2.
DIFF = "97c79245ca99737df68c1d18a483a565f99e935c9f2482b122ed541723de5e5b"


def main(mode):
    os.umask(0o077)
    env = os.environ
    if mode == "rehearse":
        check(env["GITHUB_EVENT_NAME"] == "pull_request" and env["RUNNER_ENVIRONMENT"] == "github-hosted")
        return rehearse()
    check(env["GITHUB_REPOSITORY"] == PROJECT and env["GITHUB_REF"] == "refs/heads/main"
          and env["GITHUB_ACTOR_ID"] == "13900396" and env["RUNNER_ENVIRONMENT"] == "github-hosted"
          and env["GITHUB_RUN_ATTEMPT"] == "1" and env["GITHUB_EVENT_NAME"] == "workflow_dispatch")
    session, main, candidate = env["GITHUB_RUN_ID"], env["GITHUB_SHA"], env["CANDIDATE"]
    check(re.fullmatch("[0-9]+", session) and re.fullmatch("[a-f0-9]{40}", candidate))
    check(cmd("git", "rev-parse", "HEAD").decode().strip() == main)
    check(api("/git/ref/heads/main")["object"]["sha"] == main)
    check('version: "1.4.320-1"' in Path("orca_ade/config.yaml").read_text().splitlines())
    check(not api("/git/matching-refs/tags/v" + inspect_session.VERSION))
    public = base64.b64decode(parse(Path(env["GITHUB_EVENT_PATH"]).read_bytes())["inputs"]["encryption_key"],
                              validate=True)
    check(len(public) == 32 and digest(public) == PIN)
    root = Path(env["RUNNER_TEMP"])
    keyfile = Path("/dev/shm") / ("review-" + session)
    binding = dict(session=session, main=main, candidate=candidate, pin=PIN)
    if mode == "begin":
        check(not api("/git/matching-refs/heads/" + BRANCH))
        binding["recipient"] = begin(keyfile)
        (root / "recipient.json").write_text(json.dumps(binding))
        return
    check(mode == "inspect")
    result, box = finish(root, main, candidate, keyfile.read_bytes(), public)
    keyfile.unlink()
    (root / "handoff.json").write_text(json.dumps({**binding, "encrypted_value": box}))
    (root / "inspection.json").write_text(json.dumps({**binding, **result}))
    with open(env["GITHUB_STEP_SUMMARY"], "a") as summary:
        print("## Independent inspection of 1.4.320-2", file=summary)
        print("Preparation", result["preparation"], "at", candidate, "\n", file=summary)
        print("Review SHA-256", result["review"], "\n", file=summary)
        for arch, r in result["stats"].items():
            print(f"- {arch} {r['manifest']} with {r['spdx']} SPDX records, {r['layers']} layers, "
                  f"{r['js']} JavaScript packages and {r['sources']} Debian sources.", file=summary)
        print("\nMatched shipped code and notices, layer package history, signed source indexes, "
              "SLSA and SPDX subjects and privacy policy. Review license duties and source delivery "
              "before deciding on production. This report does not authorize deployment.", file=summary)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        sys.exit("Inspection stopped. Do not approve. Recheck the public run and reviewed inputs.")
