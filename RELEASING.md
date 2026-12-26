# Releasing Orca ADE for Home Assistant

## Development

Run the [local checks](AGENTS.md#local-checks) with Python 3, PyYAML, Git,
Bash, jq, ShellCheck and actionlint. Run `python3 scripts/update_upstream.py --verify`
to check the version pins. Run container smoke tests only in disposable
containers. See [repository conventions](AGENTS.md) before changing settings.

## Repository settings

- Check commits, Actions logs and artifacts for private data. Revoke exposed
  credentials at the provider and follow the [security policy](SECURITY.md).
- Keep private vulnerability reporting enabled. Check the default branch,
  issue forms and security contact before each release.
- Check the repository description and topics. Keep default workflow
  permissions read-only and workflow approval of pull requests disabled.
  Keep the [branch ruleset](https://github.com/Romichli/homeassistant-orca/rules)
  blocking deletion and force pushes on `main`. Check that the
  publisher can still push a fast-forward commit and tag and delete its own
  `release-candidate/` or `orca-ci/` branch before requiring further protections.
- Keep a working installation and its encrypted backup available. Use a
  separate Home Assistant OS test instance for a clean install. Repository
  URLs determine app IDs, so switching URLs can produce a separate app
  with its own data. Keep credentials out of repository URLs.

## Release order

Home Assistant reads `orca_ade/config.yaml` on `main` and pulls the app version
from [GHCR](https://github.com/Romichli/homeassistant-orca/pkgs/container/homeassistant-orca).
Keep the [multi-platform image name](https://developers.home-assistant.io/docs/apps/publishing/)
free of tags and architecture placeholders. Never merge a new app version
into `main` before its versioned image is available for both platforms.
The GitHub release tag identifies the tested source commit.

## Container registry

Set `image` to `ghcr.io/romichli/homeassistant-orca`. Use a separate revision
for unrelated features. Preserve published tags and source archives.

Before preparation, confirm the organization permits package creation,
the production environment is protected and both review inputs are configured.
A new GHCR package may initially be private. If anonymous pulls fail after
the approved upload, inspect the package, its repository association and
Actions access. Have the package administrator make the reviewed package
public before retrying the same failed job under production review.
Keep the catalog unchanged until both anonymous downloads pass.

## App-only revisions

Create a `release-candidate/<version>` branch from current `main`. Increment
the app revision and update the [changelog](orca_ade/CHANGELOG.md). Check
`python3 scripts/update_upstream.py --verify` and push the branch. [Prepare app images](.github/workflows/prepare-image.yaml)
runs on each candidate push. To repeat preparation, dispatch it on that branch.
Keep the branch unchanged throughout testing and approval. Land workflow
changes on main first. The approval workflow rejects a candidate with
different workflow files.

## Dependency updates

Enable the [Renovate GitHub App](https://github.com/apps/renovate) for this
repository. It reads [renovate.json](renovate.json) on the default branch.
Check its Dependency Dashboard for pending proposals and errors. The hosted
app controls scan frequency. No additional repository secret is required.
Review dependency PRs manually. Renovate does not control the Orca
selector or merge changes to trusted workflow and build inputs.

- Renovate groups agent and Pi extension minor and patch updates on Mondays
  (UTC). Major versions are separate. Check npm install scripts and license
  changes. The installer, license inventory and agent rows in
  [VERSIONS.md](VERSIONS.md) must agree.
- Review both Home Assistant CLI binary digests against the upstream release.
  Update the [reviewed module inventory](orca_ade/licenses/README.md) and
  notices in the same PR. The license check blocks unreviewed CLI versions.
- Review Node image digest changes and GitHub Actions commit pins. Keep
  action version comments. Land workflow updates before preparing a release.

Changes to the image or installer ship with the next approved release.
For a separate release use the app-only revision procedure above.

## Protect the publisher

Keep `ORCA_PATCH_BASE` unset. Until `PUBLISHER_CLIENT_ID` is set, only an
approved `production` deployment can use the existing manual publisher.

1. Create a private organization GitHub App installed only on this repository
   with **Contents write** and mandatory metadata read. Disable webhooks.
   Use [workload federation](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/creating-a-workload-federation-policy-for-a-github-app)
   with one policy for this repository, `.github/workflows/publish-image.yaml`,
   branch `main`, event `workflow_run` only. No private App key is needed.
   If this preview or the event restriction is unavailable, stop here.
2. After an isolated rehearsal, set the repository Actions variable
   `PUBLISHER_CLIENT_ID` to the public client ID. This selects the App for
   both environments. Only the gated publish job requests OIDC. Each write
   phase uses a fresh [installation token](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/workload-federation-in-github-apps)
   and attempts revocation on exit. An exchange failure stops publication.
   The registry uses the job credential. App pushes can trigger validation.
   A published selector already equals the catalog, so preparation skips the build.
3. Keep the existing main deletion and force-push protections without exceptions.
   Add a separate [ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)
   requiring PRs and validation for `main`, allowing only this App to bypass it
   for fast-forwards. For `v*` tags restrict creation to the App, with another
   rule blocking updates and deletion without exceptions. Keep candidate refs
   outside these rules. Verify permissions in isolation before enforcement.

Protect all workflow edits. Federation trusts the workflow file on main and
OIDC permission applies to the whole job. Only trusted, pinned actions and
main scripts may run there. Never exempt Actions globally. Keep production
review enabled. Enabling patch publication is a separate decision.

## Automated upstream releases

[Auto-update upstream](.github/workflows/auto-update.yaml) checks the latest
published GitHub release of `stablyai/orca` at 05:17 and 17:17 UTC. GitHub
[can delay or drop scheduled events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
Monitor the last scheduled check, including inactivity in a public repository.
No Renovate installation, PR, token from a maintainer or merge bot is needed.
The app update in Home Assistant remains a user decision.

**Automatic publication is disabled until an administrator enables it.**
When the selector matches the catalog, a scheduled run can select a strictly
higher patch on the same major and minor. Only a published stable `vX.Y.Z`
from the expected repository and Actions bot qualifies. The release, annotated
tag, target commit, five uploaded asset IDs and digests, checksum list and both
server and browser pins are checked again after smoke testing and at review.
The commit records a fingerprint of that evidence and the policy settings.
These checks trust GitHub and upstream Actions. They cannot establish that
an unsigned tag is authentic independently of GitHub, that a mutable release
never changed between reads or that a tested binary is safe. If independent
signatures or immutable releases are required, leave automation disabled.

The workflow checks open and closed unmerged selector PRs against main,
existing candidate branches and version tags. It serializes preparation and
does not replace a pending or rejected candidate. Set `ORCA_PATCH_SKIP` to
space-separated exact tags such as `v1.4.324 v1.4.325` before removing a
rejected branch. Cancel in-flight jobs separately. A later patch needs its
own exclusion if it should also be held. A failed smoke test can be retried
on a future schedule before a branch exists.

After both smoke tests, one child of current main updates the selector,
Dockerfile, server pins, catalog, version table and changelog on
`orca-ci/<version>/<run>-1`. Its exact SHA goes to the read-only reusable
build via `workflow_call`. Completion triggers `publish-image.yaml` through
[`workflow_run`](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run).
Neither transition relies on a [push with GITHUB_TOKEN](https://docs.github.com/en/actions/concepts/security/github_token)
starting another workflow. The publisher runs only main code. It checks the
repository, workflow ID and path, scheduled event, attempt, current main,
reusable workflow revision, every required job and the three sealed artifacts.
It regenerates the entire candidate tree and checks the bot author and
committer, branch and evidence again before using the environment key.
Replays, changed workflows, mixed changes and stale results stop the run.

### Administrator opt-in

1. [Protect the publisher](#protect-the-publisher) first.
   Keep the existing protected `production` environment and its reviewer and
   key unchanged. Protect main and release tags, restrict workflow edits and
   direct writes to trusted maintainers and the publisher, and review all
   code with access to Actions or deployment credentials. Prevent untrusted
   workflows from obtaining write tokens or running privileged jobs on main.
   A branch filter alone cannot isolate workflows sharing main. If these
   controls cannot be enforced, do not enable patch publication. The existing
   deletion and force-push rule alone is insufficient. Preserve the publisher's
   ability to fast-forward main, create release tags and clean up its branches.
2. Create a separate `orca-patches` environment with **selected deployment
   branches** limited to the exact branch `main`, no tags, no bypass and no
   human reviewer. Only the publisher may use it. Generate a separate age
   identity offline. Store it as `IMAGE_REVIEW_IDENTITY` **only in this
   environment** and its public recipient as the repository Actions variable
   `ORCA_PATCH_RECIPIENT`. Never reuse the production identity or expose either
   identity as a repository or organization secret. Scheduled archives are
   encrypted to both recipients so a changed inventory can go to production
   review. Only the patch key can pass the patch recipient check.
3. Review both distributions of the stable release following the checklist
   below. Verify the review file against its published distribution hash.
   Run `python3 -m scripts.orca_patch inventory path/to/review.json` on that
   reviewed distribution and store the result in `ORCA_PATCH_INVENTORY` as a
   repository Actions variable. This pins the two component and license
   inventories, Debian package histories and additional SPDX package lists.
   A change routes the tested archives to manual production review. Inspect
   notices, sources and licensing again before updating the fingerprint.
4. Last, set repository Actions variable `ORCA_PATCH_BASE` to the full 40-digit
   SHA of the reviewed main commit containing the approved policy and build
   inputs. Its app and selector must match the published release. Every later
   commit must be a tagged, reproducible patch child. Review other changes
   before explicitly choosing a new base. The workflow ID is pinned to
   `465203835` in this repository. A recreated workflow requires code review.
   To stop automation, clear the base and cancel any pending runs. Variables
   are read when a run is queued.

### Manual updates and recovery

For a larger upgrade, a blocked patch or a deliberate retry, review and merge
a PR changing only [.github/orca-version](.github/orca-version). PR validation
applies the proposed pins in disposable checkouts on both architectures.
A push to main changing that file starts preparation. A manual dispatch on
main can prepare the selected version again. Both require production review.
The schedule leaves this pending selector alone. Inspect failed or rejected
candidates before retrying and keep release tags intact. For a partially
published scheduled release, stop automation and reconcile sources, tags,
images and the catalog manually. Never rerun an automatic approval or replace
already published bytes. See [checks and retries](#checks-and-retries).

Subscribe to **Releases** for stable updates and **Issues** for failure reports.
Check the Actions run link in the issue for the failing gate. Use Actions
failure notifications for errors that prevent issue creation. No additional
notification credential is needed.

## Image distribution review

### One-time GitHub setup

Create an environment named `production` in Settings → Environments. Require
the repository owner as reviewer, disable administrator bypass and allow
only the `main` branch. A sole maintainer must be able to approve their own
runs. Keep this environment protected. Only the publish job should use it.
Store the dedicated age private identity in the **environment secret**
`IMAGE_REVIEW_IDENTITY`. Keep a secure offline copy. Remove any repository
secret of that name. Keep the matching public recipient in the repository
Actions variable `IMAGE_REVIEW_RECIPIENT`. Never enter private keys in
workflow inputs, commits, issues or logs.

The [approval workflow](.github/workflows/publish-image.yaml) runs from
`main` after a successful preparation. Its read-only job verifies the
preparation, records the artifact IDs and digests, and shows the candidate
version, commit, image digests and review hash. A scheduled check without
a new candidate does not request approval. Check the commit, changelog,
source coverage and both image digests before approving.

### Release metadata and privacy

Buildx builders omit the raw GitHub event with
`driver-opts: provenance-add-gha=false`. Keep SPDX and SLSA provenance enabled.
A raw event can contain private contact information even on a public project.
Never publish an unchecked container index, platform tag or source archive.

The release privacy check runs before artifact upload and again from trusted
main before tagging or creating a prerelease. It checks the OCI metadata,
attestation subjects, source archive members, nested project files and notes.
Third-party Debian sources must still match signed indexes at publication.
This can require a new preparation when the mirrors change. The publisher
rechecks the approved archive hashes before registry login.

Treat new package contact lists, changed notices, images and unfamiliar
attestation formats as review items. Inspect them privately before changing
any reviewed digest in `scripts/check_release_privacy.py`. Do not remove
required attribution. These checks complement the distribution review.
They do not detect every secret, inspect arbitrary encoded data or establish
that all software inside binary layers is safe.

### Prepare and inspect

1. Use the successful upstream preparation or the manual app-only run.
   For a rehearsal, leave production unapproved. Preparation runs shared tests
   on both native runners. Each runner exports one OCI archive including an
   SPDX SBOM, imports it for the tests and verifies the Docker configuration
   against the export. An inventory records Debian packages, JavaScript
   components and license file hashes. Earlier Debian package versions still
   present in distributed layers count toward the source inventory.
2. The source job combines the two inventories. It requires the exact source
   versions in signed Debian Bookworm, updates and security indexes. It checks
   file sizes and SHA-256 values against the indexes, then cross-checks each
   source descriptor. The source tar includes Debian source packages, patches,
   both inventories, SBOMs and this project's build materials. If a version
   disappears from the mirrors, stop and review the base image or a signed
   archive snapshot. Never substitute a different version.
3. Inspect the `review-amd64`, `review-arm64` and `distribution` artifacts.
   **Treat workflow artifacts and summaries as public.** Without a recipient
   the workflow saves only review metadata. The raw images and source tar
   expire with the disposable runners. An unsealed rehearsal cannot be promoted.
4. Before preparing the first candidate, generate a dedicated [age](https://github.com/FiloSottile/age)
   key pair offline. Keep the identity private. Set the repository Actions
   variable `IMAGE_REVIEW_RECIPIENT` to the public `age1…` recipient before
   preparation. The workflow retains encrypted archives for seven days.
   Download them promptly. Do not put keys in the repository or workflow inputs.

Review the [distribution checklist](orca_ade/licenses/README.md#before-distributing-a-prebuilt-image)
for both final platform digests. Check the SBOMs, historical layers, bundled
Corepack and Yarn code, statically linked components, JavaScript attributions
and the actual source coverage. A matching filename or declared license
alone cannot establish permission to redistribute. Check any upstream notice
changes. Confirm that recipients can obtain the required sources under the
applicable licenses and keep them available for the relevant period.

### Reviewing Corepack and Yarn changes

Validation and upstream smoke tests run the following check on both native
platforms before starting Orca. For a local image, run

```bash
docker run --rm -i --network none --entrypoint python3 orca-ade-dev \
  -I - --bundles-only < scripts/image_inventory.py
```

Image preparation runs the same check on the imported OCI candidate.
Each platform's `inventory.json` records the versions, relative file names
and SHA-256 values under `bundles`. The `notices` section includes the
installed [JavaScript notices](orca_ade/licenses/javascript-notices.txt)
and the shared Apache license.

If a check fails, compare both installed distributions with the corresponding
upstream releases. Inspect changes even when the version label is unchanged.
Reconcile the bundled modules with upstream source and license files. Include
the separate Yarn cache helper and any new files or shims. Update the notices
and [license index](orca_ade/licenses/README.md) as needed.

After review, update `REVIEWED_BUNDLES` and `REVIEWED_NOTICES` in
[`scripts/image_inventory.py`](scripts/image_inventory.py) for the reviewed
inputs. Each distribution digest covers the sorted JSON mapping produced by
`json.dumps(bundle_files(directory), sort_keys=True).encode()`. Each notice
digest covers the file bytes. Rebuild both platforms and inspect the new
evidence before approval. A matching digest confirms the reviewed inputs
are unchanged. It cannot establish license compliance on its own.

### Approve in GitHub

These approval steps apply to manual production deployments. Verified
patches use the same publication steps in the separate patch environment.

1. Open **Actions → Approve and publish app images** and choose the run for
   the reviewed preparation. Check the summary and linked artifacts within
   seven days. Keep `main` and the candidate unchanged during publication.
2. Select **Review deployments**, choose **production** and select
   **Approve and deploy**. Reject unexpected requests. No manual hash,
   run ID or private key entry is needed. The protected job checks the
   branch, commit and artifact identities again before using the secret.
3. The workflow verifies the run and review hash, decrypts and checks the
   source archive, tags the commit and publishes a GitHub prerelease with
   the matching archive and download instructions. Preserve those assets.
   Temporary workflow artifacts cannot provide durable source access.
4. The registry job checks the anonymous source download and both approved
   OCI archives before login. It copies them without rebuilding, verifies
   the index and pulls both images anonymously. Only then can it promote
   `latest` for the highest release tag. The final step fast-forwards `main`
   and marks the release stable. It then checks the remote `main` and release
   tag against the approved commit and deletes only the matching remote
   `release-candidate/<version>` or `orca-ci/<version>/<run>-<attempt>` branch.
   A concurrent push to that branch prevents deletion.
5. Check the tag, release page and public downloads. On a separate test host,
   follow both README buttons, verify the image download, start the app and
   check the terminal and pairing. Disable startup pairing and confirm that
   the paired client reconnects after restart. Keep logs private.

## Checks and retries

Both architectures run linted builds, startup with and without pairing and
npm script policy checks. The amd64 runner also installs all five agent CLIs.
Failures open or update an issue. Review the failing job before retrying.

- If preparation fails, check the candidate branch, upstream files and signed
  source indexes. A changed or expired candidate needs a new review.
- A failed promotion can leave a tag, a prerelease with sources or image tags.
  Check them before retrying **failed jobs** in the same manual production run. Review the
  production deployment again and confirm that the original inputs match.
  Never move an existing tag, replace a published archive or approve a different
  image for the same version. Use a new revision if the release inputs change.
- If the final release edit fails after the catalog update, check the commit,
  tag and public pulls before retrying activation. A divergent `main` blocks
  the fast-forward. Never force-push to resolve a conflict.
- A cleanup warning leaves the stable release in place. Check the remote
  branch tip, tag and `main` before removing a leftover candidate. Preserve
  any new commits. Local branches are unaffected. Use `git fetch --prune origin`
  to remove stale remote references from a clone.
