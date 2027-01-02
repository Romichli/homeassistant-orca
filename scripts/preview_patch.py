"""Read-only rehearsal of a prepared Orca patch. Never a publication gate."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
from subprocess import run as gh_run
import urllib.request

from scripts import orca_patch as policy, update_upstream as pins
from scripts.check_release_privacy import parse, scan
from scripts.review_artifacts import approved_files


class Blocked(Exception):
    """Only fixed messages may reach the console."""


def check(ok, reason):
    if not ok:
        raise Blocked(reason)


def public(path):
    # No gh profile, environment token or write API. All path components are validated.
    with urllib.request.urlopen("https://api.github.com/" + path, timeout=20) as response:
        return parse(response.read())


def api(path):
    return public(policy.API + "/" + path)


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], stderr=subprocess.DEVNULL)


def read(sha, path):
    return git("cat-file", "blob", f"{sha}:{path.relative_to(pins.REPO)}").decode()


def parents(sha):
    return git("show", "-s", "--format=%P", sha).decode().split()


def tree(sha):
    return git("rev-parse", sha + "^{tree}").decode().strip()


def exact_change(start, end, files):
    paths = git("diff-tree", "-r", "--no-renames", "--name-only", "-z", start, end).split(b"\0")[:-1]
    check(set(paths) == {str(p.relative_to(pins.REPO)).encode() for p in files},
          "Unexpected changed files.")
    for path, data in files.items():
        name = str(path.relative_to(pins.REPO))
        check(all(git("ls-tree", sha, "--", name).startswith(b"100644 blob ") for sha in (start, end))
              and read(end, path) == data, "Unexpected file content or mode.")


def report(raw, expected):
    check(len(raw) <= 65536 and hashlib.sha256(raw).hexdigest() == expected, "Review digest mismatch.")
    doc = parse(raw)
    scan(doc)
    check(doc["sealed"] is True and re.fullmatch(policy.SHA, doc["commit"])
          and re.fullmatch(pins.VERSION + "-[1-9][0-9]*", doc["version"])
          and re.fullmatch("[1-9][0-9]*", doc["run"])
          and re.fullmatch(policy.DIGEST, doc["sources_sha256"])
          and set(doc["images"]) == {"amd64", "arm64"}, "Incomplete sealed review.")
    for arch, image in doc["images"].items():
        check(image["arch"] == arch and image["commit"] == doc["commit"]
              and all(re.fullmatch("sha256:" + policy.DIGEST, image[k])
                      for k in ("image", "index", "attestation", "config", "docker_id"))
              and all(re.fullmatch(policy.DIGEST, image[k + "_sha256"])
                      for k in ("inventory", "debian", "archive", "sbom"))
              and isinstance(image["additional_packages"], list)
              and all(isinstance(pair, list) and len(pair) == 2 and all(isinstance(v, str) for v in pair)
                      for pair in image["additional_packages"]), "Incomplete image or inventory evidence.")
    return doc


def stable(doc, digest):
    tag = "v" + doc["version"]
    release = api("releases/tags/" + tag)
    check(release["tag_name"] == tag and release["published_at"] and release["draft"] is False
          and release["prerelease"] is False
          and re.findall(r"<!-- Approved distribution ([a-f0-9]{64}) -->", release["body"]) == [digest]
          and api("git/ref/tags/" + tag)["object"]["sha"] == doc["commit"]
          and [a["digest"] for a in release["assets"] if a["name"] == "orca-sources-" + doc["version"] + ".tar"
               and a["state"] == "uploaded"] == ["sha256:" + doc["sources_sha256"]],
          "Stable release, source archive or tag mismatch.")


def trusted_gh():
    # Ignore PATH, the checkout and symlinks. Use only a private or system installation.
    local = Path.home() / ".local/bin/gh"
    gh = local if local.exists() else Path("/usr/bin/gh")
    check(gh.is_absolute() and gh.is_file() and not gh.is_relative_to(pins.REPO), "Expected a trusted gh installation.")
    for path in (gh, *gh.parents):
        info = path.lstat()
        check(not path.is_symlink() and info.st_uid in (0, os.geteuid()) and not info.st_mode & 0o022,
              "Untrusted gh installation.")
    return gh


def confirm_membership(merged, pr):
    check(re.fullmatch(policy.SHA, merged) and pr["merge_commit_sha"] == merged
          and all(type(n) is int and n > 0 for n in (pr["id"], pr["number"], pr["user"]["id"]))
          and isinstance(pr["user"]["login"], str) and pr["user"]["login"], "Incomplete PR identity.")
    try:
        # Keep gh's login local. In particular, never inherit token, host or debug overrides.
        response = gh_run([str(trusted_gh()), "api", "--hostname", "github.com", "--method", "GET",
                           f"{policy.API}/commits/{merged}/pulls"],
                          cwd="/", env={"HOME": str(Path.home()), "PATH": "/usr/bin:/bin",
                                        "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          check=True, timeout=20)
        verified = parse(response.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Blocked("Could not verify membership with gh.") from None
    # Retain the public PR for every check. Only the membership field may differ.
    check(verified == [dict(pr, author_association="MEMBER")], "Missing or inconsistent membership evidence.")


def selector(merged, target, gh_membership):
    prs = api(f"commits/{merged}/pulls")
    matches = [p for p in prs if p["merged_at"] and p["merge_commit_sha"] == merged]
    check(len(matches) == 1, "Expected one merged selector PR.")
    pr, = matches
    hidden = (gh_membership and len(prs) == 1 and pr["user"]["type"] == "User"
              and pr["author_association"] == "CONTRIBUTOR")
    if not hidden:
        check((pr["user"]["type"] == "User" and pr["author_association"] in {"OWNER", "MEMBER", "COLLABORATOR"})
              or (pr["user"]["type"] == "Bot" and pr["user"]["login"] == "renovate[bot]"),
              "Unrecognized selector PR author.")
    head, base = pr["head"]["sha"], pr["base"]["sha"]
    check(pr["base"]["repo"]["full_name"] == pr["head"]["repo"]["full_name"] == policy.REPO
          and pr["base"]["ref"] == "main" and re.fullmatch(policy.SHA, base)
          and re.fullmatch(policy.SHA, head) and parents(head) == [base]
          and (merged == head or parents(merged) == [base, head]) and tree(head) == tree(merged),
          "Unexpected selector PR origin, parent or merge tree.")
    exact_change(base, merged, {pins.TARGET: target + "\n"})

    # A fast-forward has the same SHA for both events. Require separate successful runs.
    pr_run, sha = validation(head, "pull_request", f"refs/pull/{int(pr['number'])}/merge")
    push_run, pushed = validation(merged, "push", "refs/heads/main")
    check(pr_run != push_run and pushed == merged, "Unexpected main validation revision.")
    # Merged PRs can have an empty pull_requests array. Bind the tested merge by its tree.
    tested = api("git/commits/" + sha)
    check(tested["sha"] == sha and tested["tree"]["sha"] == tree(merged)
          and [p["sha"] for p in tested["parents"]] == [base, head], "Different PR tree tested.")
    if hidden:
        confirm_membership(merged, pr)
    return base


def validation(head, event, ref):
    runs = api(f"actions/runs?event={event}&head_sha={head}")
    check(runs["total_count"] == len(runs["workflow_runs"]), "Incomplete validation history.")
    validations = [r for r in runs["workflow_runs"] if r["workflow_id"] == 465203841]
    check(len(validations) == 1, "Expected one validation run for each of the PR and main.")
    run, = validations
    build, = run["referenced_workflows"]
    sha = build["sha"]
    check(run["head_sha"] == head and run["head_repository"]["full_name"] == policy.REPO
          and run["repository"]["full_name"] == policy.REPO
          and run["path"] == ".github/workflows/validate.yaml" and run["event"] == event
          and (event != "push" or run["head_branch"] == "main")
          and run["conclusion"] == "success" and run["status"] == "completed" and run["run_attempt"] == 1
          and re.fullmatch(policy.SHA, sha) and build["ref"] == ref
          and build["path"] == f"{policy.REPO}/.github/workflows/build.yaml@{sha}",
          "Unverified PR or main validation.")
    number = int(run["id"])
    jobs = api(f"actions/runs/{number}/attempts/1/jobs?per_page=100")
    check(all(job["status"] == "completed" for job in jobs["jobs"]), "Unfinished validation jobs.")
    expected = {"build / lint", "build / build (amd64)", "build / build (arm64)"}
    try:
        policy.verify_jobs(jobs, head, number, expected, "build / sources")
    except SystemExit:
        raise Blocked("Missing or unexpected PR or main checks.") from None
    return number, sha


def preparation(doc, merged):
    number = int(doc["run"])
    path = f"actions/runs/{number}"
    run = api(path)
    policy.verify_run(run, merged, number, event="push", lookup=public)
    metadata = api(path + "/artifacts")
    approved_files(metadata, doc["run"], merged)
    check(all(a["workflow_run"]["repository_id"] == a["workflow_run"]["head_repository_id"]
              == run["repository"]["id"] and a["workflow_run"]["head_branch"] == "main"
              for a in metadata["artifacts"]), "Foreign artifacts.")


def assess(previous, candidate, trusted, digest=None, *, gh_membership=False):
    old = report(previous, trusted)
    stable(old, trusted)
    replay = digest is None
    if replay:
        digest = hashlib.sha256(candidate).hexdigest()
    new = report(candidate, digest)
    base, child = old["commit"], new["commit"]
    merged, = parents(child)
    version, revision = new["version"].split("-")
    current = old["version"].split("-")[0]
    tag = "v" + version
    check(revision == "1" and tuple(map(int, version.split("."))) > tuple(map(int, current.split("."))),
          "Expected a strictly newer upstream version and first app revision.")
    if replay:
        stable(new, digest)
    else:
        # Only a successful empty listing proves absence. Never infer it from a failed lookup.
        target = "v" + new["version"]
        check(not git("tag", "--list", target) and api("git/matching-refs/tags/" + target) == [],
              "Target release tag already exists or could not be ruled out.")
        branch = f"orca-ci/{new['version']}/{new['run']}-1"
        check(api("releases/latest")["tag_name"] == "v" + old["version"]
              and api("git/ref/heads/main")["object"]["sha"] == merged
              and api("git/ref/heads/" + branch)["object"]["sha"] == child,
              "Stale base, preparation or candidate.")

    bot = "41898282+github-actions[bot]" + "@" + "users.noreply.github.com"
    check(git("show", "-s", "--format=%ae %ce%n%B", child).decode().strip()
          == f"{bot} {bot}\nchore: release {version}-1 (Orca {version})",
          "Unexpected release commit identity or message.")
    try:
        preparation(new, merged)
    except (ValueError, SystemExit):
        raise Blocked("Preparation jobs or sealed artifacts failed verification.") from None
    parent = selector(merged, tag, gh_membership)
    check(git("describe", "--first-parent", "--tags", "--abbrev=0", "--match", "v*-*", parent).strip()
          == ("v" + old["version"]).encode() and git("rev-parse", "refs/tags/v" + old["version"]).strip()
          == base.encode() and read(parent, pins.TARGET) == "v" + current + "\n"
          and pins.single(r'^version: "([^"]+)"$', read(parent, pins.CONFIG)) == old["version"]
          and pins.single(r"^ARG ORCA_VERSION=(.*)$", read(parent, pins.DOCKERFILE)) == current,
          "Unexpected prior release or pending selector.")
    upstream = "repos/" + policy.UPSTREAM
    release = public(upstream + ("/releases/tags/" + tag if replay else "/releases/latest"))
    check(release["tag_name"] == tag and release["published_at"], "Wrong upstream release.")
    try:
        checksums, _ = policy.upstream_evidence(release, tag, public)
    except SystemExit:
        raise Blocked("Upstream release, tag, upload provenance or checksums failed verification.") from None
    expected = pins.generated(current, old["version"], version, checksums, lambda path: read(merged, path))
    exact_change(merged, child, expected)

    reasons = []
    if parent != base:
        reasons.append("intervening commits since the trusted release")
    try:
        policy.patch(current, version)
    except SystemExit:
        reasons.append("major or minor upgrade")
    if policy.inventory(old) != policy.inventory(new):
        reasons.append("component, license, Debian layer or SPDX inventory changed")
    if reasons:
        return "REVIEW", ", ".join(reasons)
    return "ELIGIBLE", "only the stable patch and generated pins changed with matching inventories"


def preview(*args, gh_membership=False):
    try:
        return assess(*args, gh_membership=gh_membership)
    except Blocked as exc:
        return "BLOCK", str(exc)
    except (Exception, SystemExit):
        # Never echo API errors, paths, untrusted metadata or workflow commands.
        return "BLOCK", "missing or inconsistent Git, GitHub, build or artifact evidence"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("previous")
    parser.add_argument("candidate")
    parser.add_argument("--trusted", required=True, help="reviewed baseline report SHA-256")
    parser.add_argument("--gh-membership", action="store_true", help="confirm hidden PR membership with one gh GET")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--digest", help="candidate review SHA-256 from the independent approval summary")
    mode.add_argument("--replay", action="store_true", help="check an already published candidate")
    args = parser.parse_args()
    try:
        with open(args.previous, "rb") as previous, open(args.candidate, "rb") as candidate:
            decision, reason = preview(previous.read(65537), candidate.read(65537), args.trusted, args.digest,
                                       gh_membership=args.gh_membership)
    except OSError:
        decision, reason = "BLOCK", "Missing or unreadable review file."
    print("Historical replay only, no current approval" if args.replay else "Preparation preview", decision, reason, sep=" | ")
    print("Technical simulation only. Review upstream behavior and account access before approval.")
