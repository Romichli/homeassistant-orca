"""Policy for scheduled Orca releases. Only execute from trusted main."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from scripts import update_upstream as pins

REPO = "Romichli/homeassistant-orca"
UPSTREAM = "stablyai/orca"
API = f"repos/{REPO}"
AUTO = ".github/workflows/auto-update.yaml"
SHA = r"[0-9a-f]{40}"
DIGEST = r"[0-9a-f]{64}"
env = os.environ


def require(condition, reason):
    if not condition:
        sys.exit("Manual review required. " + reason)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", path]))


def pages(path):
    result = json.loads(subprocess.check_output(["gh", "api", "--paginate", "--slurp", path]))
    require(result and all(isinstance(page, list) for page in result), "Incomplete GitHub response.")
    return [entry for page in result for entry in page]


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def inventory(report):
    """Cover both complete inventories, historical layers and extra SPDX packages."""
    images = report["images"]
    require(set(images) == {"amd64", "arm64"}, "Missing platform inventory.")
    return fingerprint({arch: [image["inventory_sha256"], image["debian_sha256"], image["additional_packages"]]
                        for arch, image in images.items()})


def patch(current, version):
    require(re.fullmatch(pins.VERSION, version), "Expected a stable version.")
    old, new = (list(map(int, v.split("."))) for v in (current, version))
    require(old[:2] == new[:2] and new > old, "Only increasing same-minor patches qualify.")


def regenerate(parent, child, version, checksums):
    """Recreate all tracked bytes and modes without executing anything from child."""
    require(git("show", "-s", "--format=%P", child) == parent, "Unexpected commit parent.")
    current, app = pins.pins()
    patch(current, version)
    require(pins.TARGET.read_bytes() == f"v{current}\n".encode(), "A manual target is pending.")
    pins.TARGET.write_text(f"v{version}\n")
    pins.apply(current, app, version, checksums)
    require(subprocess.run(["git", "diff", "--no-ext-diff", "--quiet", child, "--"]).returncode == 0,
            "The commit differs from the generated patch.")


def trusted_base(head):
    """Replay only published patch commits since the administrator's reviewed SHA."""
    base = env.get("ORCA_PATCH_BASE", "")
    require(re.fullmatch(SHA, base) and re.fullmatch(DIGEST, env.get("ORCA_PATCH_INVENTORY", ""))
            and re.fullmatch("age1[a-z0-9]{58}", env.get("ORCA_PATCH_RECIPIENT", ""))
            and env["ORCA_PATCH_RECIPIENT"] != env["IMAGE_REVIEW_RECIPIENT"],
            "Configure the reviewed patch base, inventory and separate recipient first.")
    if base == head:
        return
    commits = git("rev-list", "--reverse", "--first-parent", f"{base}..{head}").splitlines()
    require(commits and git("show", "-s", "--format=%P", commits[0]) == base, "Unrelated baseline.")
    # Only the six release files may vary. Start with their reviewed contents.
    for path in (pins.TARGET, pins.DOCKERFILE, pins.CONFIG, pins.VERSIONS, pins.CHANGELOG, pins.CHECKSUMS):
        relative = path.relative_to(pins.REPO)
        path.write_bytes(subprocess.check_output(["git", "show", f"{base}:{relative}"]))
    require(subprocess.run(["git", "diff", "--quiet", base, "--"]).returncode == 0,
            "Main has changes outside the reviewed release files.")
    for commit in commits:
        data = json.loads(git("show", f"{commit}:orca_ade/orca-checksums.json"))
        version = data["version"]
        patch(pins.pins()[0], version)
        require(git("rev-parse", f"refs/tags/v{version}-1") == commit, "Expected a published patch.")
        docker = git("show", f"{commit}:orca_ade/Dockerfile")
        data["browser"] = {arch: pins.single(rf"^ +--arg browser_{arch} ({DIGEST}) ", docker)
                           for arch in ("amd64", "arm64")}
        regenerate(base, commit, version, data)
        base = commit


def check_proposals(tag):
    skipped = env.get("ORCA_PATCH_SKIP", "").split()
    require(all(re.fullmatch("v" + pins.VERSION, item) for item in skipped), "Invalid patch exclusion list.")
    require(tag not in skipped, "Version excluded by maintainer.")
    for pr in pages(f"{API}/pulls?state=all&base=main&per_page=100"):
        if pr["merged_at"] is not None:
            continue
        files = pages(f"{API}/pulls/{int(pr['number'])}/files?per_page=100")
        require(len(files) < 3000, "Cannot rule out a competing selector edit.")
        for item in files:
            if ".github/orca-version" in (item["filename"], item.get("previous_filename")):
                require(pr["state"] == "closed" and item.get("patch")
                        and "+" + tag not in item["patch"].splitlines(),
                        "An open or rejected selector PR conflicts with this release.")


def upstream_evidence(release, tag, lookup):
    upstream = "repos/" + UPSTREAM
    repo = lookup(upstream)
    tagged = lookup(f"{upstream}/releases/tags/{tag}")
    # Download counters may change between calls. Bind the release and all asset identities.

    def identity(item):
        return [(a["name"], a["id"], a["digest"]) for a in item["assets"]]

    require(repo["id"] == 1183888342 and repo["full_name"] == UPSTREAM
            and tagged["id"] == release["id"] and tagged["tag_name"] == tag
            and tagged["draft"] is False and tagged["prerelease"] is False
            and identity(tagged) == identity(release)
            and release["url"] == f"https://api.github.com/{upstream}/releases/{int(release['id'])}"
            and release["author"]["id"] == 41898282 and release["target_commitish"] == "main",
            "The latest release and bot provenance must match the upstream tag.")
    ref = lookup(f"{upstream}/git/ref/tags/{tag}")
    obj = ref["object"]
    require(ref["ref"] == "refs/tags/" + tag and obj["type"] == "tag" and re.fullmatch(SHA, obj["sha"]),
            "Expected an annotated upstream tag.")
    annotated = lookup(f"{upstream}/git/tags/{obj['sha']}")
    commit = annotated["object"]
    require(annotated["sha"] == obj["sha"] and annotated["tag"] == tag
            and commit["type"] == "commit" and re.fullmatch(SHA, commit["sha"]),
            "Invalid upstream tag binding.")
    names = {"orca-server-sha256sums.txt", *(f"orca-server-linux-{a}.tar.gz" for a in pins.ARCHES),
             *(f"orca-ide_{tag[1:]}_{a}.deb" for a in ("amd64", "arm64"))}
    assets = []
    for asset in release["assets"]:
        name = asset["name"]
        if name in names:
            require(asset["state"] == "uploaded" and asset["size"] > 0 and asset["uploader"]["id"] == 41898282
                    and asset["browser_download_url"] == f"https://github.com/{UPSTREAM}/releases/download/{tag}/{name}",
                    "Unexpected upload provenance.")
            assets.append((name, asset["id"], asset["digest"]))
    checksums = pins.upstream_checksums(tag[1:], release)
    return checksums, [release["id"], release["published_at"], obj["sha"], commit["sha"], sorted(assets)]


def provenance(release, tag):
    checksums, evidence = upstream_evidence(release, tag, api)
    return checksums, fingerprint(evidence + [env["ORCA_PATCH_BASE"], env["ORCA_PATCH_INVENTORY"],
                                              env["ORCA_PATCH_RECIPIENT"]])


def select(candidate=None):
    head = env["GITHUB_SHA"]
    require(env["GITHUB_REPOSITORY"] == REPO and env["GITHUB_REF"] == "refs/heads/main"
            and git("rev-parse", "HEAD") == head and env["GITHUB_RUN_ATTEMPT"] == "1"
            and env["GITHUB_EVENT_NAME"] == ("workflow_run" if candidate else "schedule"),
            "Expected a first attempt on trusted main.")
    current, app = pins.pins()
    release = api(f"repos/{UPSTREAM}/releases/latest")
    tag = release["tag_name"]
    require(re.fullmatch("v" + pins.VERSION, tag) and release["draft"] is False
            and release["prerelease"] is False and release["published_at"], "Invalid latest stable release.")
    if not candidate and not env.get("EVIDENCE") and tag == "v" + current:
        print("update=false")
        return
    print(f"Checking {tag} against {app}", file=sys.stderr)
    patch(current, tag[1:])
    require(pins.TARGET.read_bytes() == f"v{current}\n".encode(), "Manual selector takes precedence.")
    trusted_base(head)
    check_proposals(tag)
    require(api(f"{API}/releases/latest")["tag_name"] == "v" + app
            and subprocess.run(["git", "merge-base", "--is-ancestor", f"refs/tags/v{app}", head]).returncode == 0,
            "Catalog and stable release differ.")
    checksums, evidence = provenance(release, tag)
    version = tag[1:] + "-1"
    refs = git("ls-remote", "--refs", "origin", "refs/heads/main", f"refs/tags/v{version}",
               f"refs/heads/orca-ci/{version}/*", f"refs/heads/release-candidate/{version}").splitlines()
    expected = [head + "\trefs/heads/main"]
    if candidate:
        expected.append(candidate + "\trefs/heads/" + env["CANDIDATE_BRANCH"])
    require(sorted(refs) == sorted(expected), "Main moved or a candidate or release already exists.")
    if candidate:
        bot = "41898282+github-actions[bot]" + "@" + "users.noreply.github.com"
        require(git("show", "-s", "--format=%ae %ce", candidate) == f"{bot} {bot}",
                "Unexpected release author or committer.")
        message = f"chore: release {version} (Orca {tag[1:]})\n\nOrca-Patch: {evidence}"
        require(git("show", "-s", "--format=%B", candidate) == message,
                "Release, policy or upstream tag changed since smoke testing.")
        regenerate(head, candidate, tag[1:], checksums)
    elif env.get("EVIDENCE"):
        require(env["EVIDENCE"] == evidence, "Upstream or policy changed after selection.")
        pins.TARGET.write_text(tag + "\n")
    else:
        print(f"latest={tag[1:]}\nupdate=true\nevidence={evidence}\nchecksums={json.dumps(checksums)}")


def verify_run(run, sha, number, *, event="schedule", lookup=None):
    require(run["repository"]["full_name"] == run["head_repository"]["full_name"] == REPO
            and run["id"] == number and run["status"] == "completed" and run["conclusion"] == "success"
            and run["event"] == event and run["head_branch"] == "main" and run["head_sha"] == sha
            and run["path"] == AUTO and run["workflow_id"] == 465203835 and run["run_attempt"] == 1
            and run["referenced_workflows"] == [{"path": f"{REPO}/.github/workflows/build.yaml@{sha}",
                                                  "ref": "refs/heads/main", "sha": sha}],
            "Unexpected preparation workflow, attempt or revision.")
    jobs = (lookup or api)(f"{API}/actions/runs/{number}/attempts/1/jobs?per_page=100")
    expected = {"check", "smoke (amd64)", "smoke (arm64)", "Prepare release commit", "review"}
    expected.update("Build and test the release commit / " + name for name in
                    ("lint", "build (amd64)", "build (arm64)", "sources"))
    verify_jobs(jobs, sha, number, expected, "Report update failure")


def verify_jobs(jobs, sha, number, expected, skipped):
    """Require each success exactly once and only the specified skipped job."""
    expected = set(expected)
    require(jobs["total_count"] == len(jobs["jobs"]) == len(expected) + 1, "Incomplete preparation.")
    for job in jobs["jobs"]:
        require(job["head_sha"] == sha and job["run_id"] == number and job["run_attempt"] == 1
                and ((job["name"] in expected and job["conclusion"] == "success")
                     or (job["name"] == skipped and job["conclusion"] == "skipped")),
                "Missing or unexpected build result.")
        expected.discard(job["name"])
    require(not expected, "Missing release checks.")


def review():
    tmp = Path(env["RUNNER_TEMP"])
    run = json.loads((tmp / "run.json").read_text())
    report = json.loads((tmp / "approved/distribution/review.json").read_text())
    number = int(env["REVIEW_RUN"])
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())["workflow_run"]
    require(event["id"] == number and event["run_attempt"] == 1 and event["event"] == "schedule"
            and event["head_sha"] == env["GITHUB_SHA"] and event["workflow_id"] == run["workflow_id"]
            and env["CANDIDATE_BRANCH"] == f"orca-ci/{report['version']}/{number}-1",
            "Stale or unrelated preparation event.")
    verify_run(run, env["GITHUB_SHA"], number)
    select(env["CANDIDATE_SHA"])
    if inventory(report) != env["ORCA_PATCH_INVENTORY"]:
        print("::warning::Distribution inventory changed. Review manually in production.")
        require(env.get("PUBLISH_ENV", "production") == "production", "Distribution inventory changed.")
    else:
        require(env.get("PUBLISH_ENV", "orca-patches") == "orca-patches", "Unexpected environment.")
        with open(env["GITHUB_OUTPUT"], "a") as output:
            print("automatic=true", file=output)


if __name__ == "__main__":
    if sys.argv[1] == "inventory":
        print(inventory(json.loads(Path(sys.argv[2]).read_text())))
    elif sys.argv[1] == "review":
        review()
    elif sys.argv[1] == "select":
        select()
    else:
        sys.exit("Unknown patch policy operation")
