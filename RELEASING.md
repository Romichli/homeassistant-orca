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
  Keep the [branch ruleset](https://github.com/rboeters/homeassistant-orca/rules)
  blocking deletion and force pushes on `main`. Check that the
  updater can still push a fast-forward commit and tag and delete its own
  temporary branch before requiring any further protections.
- Keep a working installation and its encrypted backup available. Use a
  separate Home Assistant OS test instance for a clean install. Repository
  URLs determine app IDs, so switching URLs can produce a separate app
  with its own data. Keep credentials out of repository URLs.

## First GitHub release

The first GitHub release follows the [automated upstream release process](#automated-upstream-releases)
for the first stable Orca version after 1.4.313. Leave the existing 1.4.313
app revisions untagged. They remain in the changelog for users who installed
the app directly from the repository.

## App-only revisions

1. Check the version and working tree on the exact commit you intend to
   release. For new app changes, increment the revision and update the changelog. The live
   badges read the version fields in `config.yaml` and `orca-checksums.json`
   on `main`. Badge images can be cached.

   ```bash
   git status --short --branch
   git rev-parse HEAD
   python3 scripts/update_upstream.py --verify
   ```

2. Check that the commit is on the default branch and **Validate** succeeded
   for that exact SHA. Require lint, regression tests and both architecture
   builds, including startup with and without pairing. Check that the tag
   and release do not already exist. Never move an existing release tag.
3. Verify anonymous access to the repository. On the test instance use
   both README buttons in order.
   Confirm that Supervisor builds locally, the app starts, the terminal
   works and the intended client can pair. Turn off startup pairing, restart
   the app and verify the paired client reconnects. Keep logs private.
4. With release approval, create a GitHub Release from the tested commit.
   Use the tag `v<app-version>` and the title `Orca ADE <app-version>`.
   Use the matching [changelog](orca_ade/CHANGELOG.md) section.
   Verify the tag points to the exact SHA and check the release page after publishing.

## Automated upstream releases

The [updater](.github/workflows/auto-update.yaml) checks for updates daily
at 05:17 UTC. Running it manually on `main` uses the same publication
process. Only a newer stable Orca version triggers a release, resetting
the app revision to `-1`. Its publication job pushes a
tested commit to main, creates a tag and deletes the temporary branch in
one atomic push. Review branch or tag rules for compatibility with that
push. A rule requiring pull requests on main would require a change to this
workflow. The GitHub release notes include the matching changelog entry,
a brief description and links to the installation instructions, permissions
and user guide at the published tag.

## Checks and retries

- `validate.yaml` runs offline regression tests, linters, manifest checks,
  image builds and entrypoint smoke tests on native amd64 and arm64 runners.
  The updater uses the same runners for its candidate smoke tests. Tests wait for
  server readiness and TCP connectivity with startup pairing both enabled
  and disabled. They verify the pairing output without printing it and
  reject the fallback to in-process terminals, which lose sessions on a server
  restart. Both architectures test rejection of unreviewed npm install scripts
  offline. The amd64 job installs all five supported agents and checks their versions.
- `auto-update.yaml` checks for a newer stable Orca version daily on main.
  The updater compares the GitHub asset digests with Orca's checksum list,
  tests both architectures and checks the digests again before preparing the
  release commit. The shared `build.yaml` workflow runs the full validation
  suite on that exact commit, including lint, regression tests and both builds.
- After both builds pass, the updater pushes main and the tag together,
  removes the temporary branch and creates a GitHub Release from the changelog.
  Failures open or update an issue. A failed build can leave a temporary branch.
  A failure after the atomic push can leave main and the tag published. Retry
  **failed jobs** in the same run to finish that release.
- Only the manual `publish-image.yaml` workflow can publish to GitHub Container
  Registry (GHCR). It defaults to [preparation and inspection](#prepare-and-inspect).
  Publishing an image does not change how Supervisor installs this app.

## Image distribution review

The app still builds locally. Keep `image:` out of the manifest while preparing
images. A release approval for the repository does not authorize distribution
of the binaries. The [manual image workflow](.github/workflows/publish-image.yaml)
has separate preparation and promotion modes.

### Prepare and inspect

1. Run **Prepare or publish reviewed app images** with **publish** unchecked.
   For a rehearsal, leave the other fields blank. This runs the shared tests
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
4. To retain a candidate, generate a dedicated [age](https://github.com/FiloSottile/age)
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

### After explicit approval

- Use the exact preparation commit for the release tag. Preserve the approved
  preparation run ID and the SHA-256 of `distribution/review.json` independently.
  Check the per-platform file hashes in that document. Decrypt the source
  archive offline with `age -d -i /private/key -o sources.tar distribution/sources.tar.age`.
  Verify its `sources_sha256` before use.
- Make the verified archive available as `orca-sources-<version>.tar` on
  GitHub Release `v<version>`. Include download instructions, checksums and
  any other required build materials alongside the binaries. Workflow artifacts
  are temporary and do not provide durable source access.
- For manual promotion, configure the dedicated identity as the Actions
  secret `IMAGE_REVIEW_IDENTITY` only for the trusted workflow. Run at the
  approved release tag with **publish** selected and enter the run ID and
  approved review hash. The job checks the run, tag, public source hash,
  decrypted archives and OCI digests before GHCR login. It copies the
  reviewed archives and promotes the verified multi-platform index by digest.
  Confirm the published digests and anonymous access on both architectures.
  Expired or changed candidates require a new preparation and review.
