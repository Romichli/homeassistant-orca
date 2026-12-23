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

## First Romichli release

The imported catalog keeps the verified original image for 1.4.320-1.
Every subsequent candidate must set the untagged image to
`ghcr.io/romichli/homeassistant-orca`. The upstream updater does this
automatically. Use a separate revision for unrelated pending features.
Historical releases document original builds and link to their original
sources. Never republish those version tags as new images.

Before preparation, confirm the organization permits package creation,
the production environment is protected and the applicable review procedure below is ready.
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
Renovate merges minor and patch PRs on a subsequent run once all checks
pass. It rebases outdated branches and waits for fresh results. Renovate
handles the merge itself, so GitHub's native auto-merge can stay disabled.
Major upgrades, pinning and digest-only changes require a manual merge.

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

## Automated upstream releases

Renovate tracks stable GitHub releases of `stablyai/orca` in
[.github/orca-version](.github/orca-version). When a PR changes the target,
both architecture builds verify the proposed release and apply its pins
in the disposable checkout before building and testing the image.
Merging the target into `main` starts [preparation](.github/workflows/auto-update.yaml).
The catalog and Dockerfile still identify the published version. The daily
05:17 UTC run retries the selected target and skips a successful preparation
for the same version and base for six days. A manual run on `main` can
prepare it again sooner. None of these runs selects a newer tag.

Preparation verifies the exact release and its checksums, runs smoke tests
on both native architectures, then checks the pins again and stages revision
`-1` on `orca-ci/<version>/<run>-<attempt>`. The shared build tests the staged
commit and collects the sealed images and corresponding sources. The run
summary lists the candidate branch, commit and review hash.

**Publication always needs a separate manual approval.** Preparation has
no package write access. Only the approved publisher advances the catalog,
production images, release tags and GitHub Releases.

## Image distribution review

### One-time GitHub custody for 1.4.320-2

This exception is limited to the first Romichli registry migration. The
owner accepted temporary GitHub custody without a recoverable offline
identity for this revision. Do not configure or change the usual
`IMAGE_REVIEW_*` settings for this process. Auto-update and other releases
have no route to the dedicated `production` secret
`MIGRATION_14320_2_IDENTITY`. No job in this exception can approve a release.

#### Operator checklist

1. After review and integration, verify the upstream tag, current main,
   package creation policy, unused candidate branch and version tag, and
   the required owner review on production with only main and no bypass.
   Verify the temporary name is absent from every scope. Keep one operator
   in charge. Prepare one local child of main changing only the manifest
   and changelog. Compare the SHA-256 of
   `git diff --binary --full-index origin/main HEAD` with `DIFF` in
   `scripts/migration_session.py`. Do not push yet.
2. Check the [environment public key](https://docs.github.com/en/rest/actions/secrets#get-an-environment-public-key)
   against `PIN` (SHA-256 of the decoded key). If rotated, stop for review.
   Dispatch **Inspect sealed migration** on that main as the owner with
   this public encryption key and exact local candidate commit. The online
   hosted runner generates an age identity in a network namespace without
   external interfaces. It holds it in memory storage until inspection ends.
   Only the public recipient is shared at this stage.
3. Wait for the recipient artifact. Push the exact candidate once to
   `release-candidate/1.4.320-2` within the inspector's 50-minute window.
   The preparation checks the live session, actor, parent and pinned diff
   before accepting the recipient. The independent job checks the immutable
   artifact IDs, ZIP and archive digests, subjects, sealed build materials,
   signed Debian sources, historical package rows and shipped files. Its
   baseline comes from the original 1.4.320-1 platforms. No dependency change
   is expected. Review any discrepancy privately before changing a pin.
4. Only after successful inspection, check the exact main, candidate and
   preparation against the inspection summary. Use an isolated trusted
   administrator client to check each artifact's source run, ID, expiration
   and ZIP digest. Check the inspection SHA-256 in the approval summary
   against the sorted JSON report and the report's `envelope_sha256` against
   the decoded handoff. The one-day handoff is public ciphertext sealed
   for GitHub's pinned key. Check both JSON records for the same session,
   main, candidate and pin. Never log the body or paste it into a form.
5. Check the environment protections, encryption key and name absence again.
   With separate authorization, forward only the sealed `encrypted_value`
   plus GitHub's current `key_id` over stdin to the
   [environment secret API](https://docs.github.com/en/rest/actions/secrets#create-or-update-an-environment-secret)
   for the dedicated name. GitHub allows updates as well as creation.
   Stop on any conflict or uncertain result. Verify creation by name.
6. Review the report and distribution checklist below before the owner
   decides on the linked production deployment. GitHub hosts both runners.
   The inspection is independent of the builder but shares its provider.
   It cannot establish distribution rights or rule out every private value.
   The protected publisher rechecks the same report and archives after
   approval. Keep the report and preparation artifacts intact for seven days.

#### Recovery and retirement

If inspection fails or expires before publication, do not approve or
reuse an old preparation. A lost identity requires a new reviewed session,
a fresh commit and an explicit decision about any occupied branch. Never
overwrite an existing secret or move a tag. After partial publication,
preserve evidence and follow the exact retry policy below. Changed or lost
published inputs may require another revision using normal offline custody.
After resolution and explicit authorization, compare creation metadata,
remove only this session's dedicated secret and any remaining handoff,
verify absence by name and retire this exception through a reviewed change.
Do not remove the production environment or ordinary release settings.

### One-time GitHub setup for ordinary releases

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
4. For ordinary releases, before the first candidate, generate a dedicated [age](https://github.com/FiloSottile/age)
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
  Check them before retrying **failed jobs** in the same run. Review the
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
