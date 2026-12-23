"""Bind a single migration to a trusted live inspector and later to its receipt."""
import io
import json
import os
from pathlib import Path
import re
import sys
import time
import zipfile

from scripts.check_release_privacy import check, parse, digest
from scripts.migration_session import (
    PROJECT, PIN, api, cmd, BASE, BRANCH, candidate_diff, validate_preparation,
)
from scripts.inspect_session import VERSION
from scripts.review_artifacts import approved_files


def validate_session(run, main, candidate):
    check(run["path"] == ".github/workflows/inspect-migration.yaml"
          and run["event"] == "workflow_dispatch" and run["head_branch"] == "main"
          and run["head_sha"] == main and run["run_attempt"] == 1
          and run["head_repository"]["full_name"] == PROJECT
          and run["actor"]["id"] == 13900396
          and run["display_title"] == "Inspect migration " + candidate)


def session_for(main, candidate):
    check(api("/git/ref/heads/main")["object"]["sha"] == main)
    check(api("/git/ref/heads/" + BRANCH)["object"]["sha"] == candidate)
    runs = api("/actions/workflows/inspect-migration.yaml/runs?event=workflow_dispatch&head_sha=" + main)
    check(runs["total_count"] == len(runs["workflow_runs"]))
    current, = [r for r in runs["workflow_runs"] if r["display_title"] == "Inspect migration " + candidate]
    validate_session(current, main, candidate)
    return current


def document(session, main, name):
    metadata = api("/actions/runs/" + session + "/artifacts")
    artifact, = [a for a in metadata["artifacts"] if a["name"] == name]
    origin = artifact["workflow_run"]
    check(str(origin["id"]) == session and origin["head_sha"] == main)
    check(not artifact["expired"] and 0 < artifact["size_in_bytes"] <= 65536)
    raw = cmd("gh", "api", BASE + "/actions/artifacts/" + str(artifact["id"]) + "/zip", auth=True)
    check("sha256:" + digest(raw) == artifact["digest"])
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entry, = z.infolist()
        check(entry.filename == name + ".json" and 0 < entry.file_size <= 8192)
        return parse(z.read(entry))


def recipient(main, candidate, run):
    validate_preparation(run, candidate)
    candidate_diff(main, candidate)
    current = session_for(main, candidate)
    check(current["status"] == "in_progress")
    session = str(current["id"])
    binding = document(session, main, "recipient")
    public = binding["recipient"]
    check(binding == dict(session=session, main=main, candidate=candidate, pin=PIN, recipient=public))
    check(re.fullmatch("age1[023456789acdefghjklmnpqrstuvwxyz]{58}", public))
    return public


def match(result, session, main, candidate, run, review, artifacts):
    check(result["session"] == session and result["main"] == main and result["candidate"] == candidate
          and result["pin"] == PIN and result["preparation"] == run and result["review"] == review
          and result["artifacts"] == artifacts and set(result["stats"]) == {"amd64", "arm64"})
    check(re.fullmatch("[a-f0-9]{64}", result["envelope_sha256"]))


def gate(main, candidate, run, tmp, expected=None):
    prep = parse((tmp / "run.json").read_bytes())
    validate_preparation(prep, candidate)
    check(str(prep["id"]) == run and prep["conclusion"] == "success")
    candidate_diff(main, candidate)
    raw = (tmp / "approved/distribution/review.json").read_bytes()
    review = parse(raw)
    check(review["version"] == VERSION and review["commit"] == candidate and review["run"] == run)
    files = approved_files(parse((tmp / "artifacts.json").read_bytes()), run, candidate)
    fingerprint = digest(json.dumps(files, sort_keys=True).encode())
    for _ in range(60):
        current = session_for(main, candidate)
        if current["status"] == "completed":
            check(current["conclusion"] == "success")
            session = str(current["id"])
            result = document(session, main, "inspection")
            match(result, session, main, candidate, run, digest(raw), fingerprint)
            for arch in ("amd64", "arm64"):
                check(result["stats"][arch]["manifest"] == review["images"][arch]["image"])
            stamp = digest(json.dumps(result, sort_keys=True).encode())
            check(expected is None or expected == stamp)
            return session, stamp
        check(expected is None and current["status"] == "in_progress")
        time.sleep(20)
    raise ValueError()


def main(mode):
    env = os.environ
    check(env["GITHUB_REPOSITORY"] == PROJECT)
    if mode == "recipient":
        run = api("/actions/runs/" + env["GITHUB_RUN_ID"])
        value = recipient(cmd("git", "rev-parse", "HEAD").decode().strip(), env["GITHUB_SHA"], run)
        with open(env["GITHUB_OUTPUT"], "a") as out:
            print("recipient=" + value, file=out)
        return
    check(mode in ("verify", "recheck") and env["GITHUB_REF"] == "refs/heads/main")
    expected = env["INSPECTION"] if mode == "recheck" else None
    session, stamp = gate(env["GITHUB_SHA"], env["CANDIDATE_SHA"], env["REVIEW_RUN"],
                          Path(env["RUNNER_TEMP"]), expected)
    check(re.fullmatch("[0-9]+", session))
    with open(env["GITHUB_OUTPUT"], "a") as out:
        print("verified=true" if expected else "inspection=" + stamp, file=out)
    with open(env["GITHUB_STEP_SUMMARY"], "a") as out:
        print(f"\n[Independent inspection](https://github.com/{PROJECT}/actions/runs/{session})", file=out)
        print(f"\nInspection SHA-256 {stamp}", file=out)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        sys.exit("Independent evidence missing or inconsistent. Do not approve.")
