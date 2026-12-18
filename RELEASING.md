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
  Registry (GHCR). By default it runs the build checks only. Publishing requires
  selecting `publish` on main or a matching version tag. Review the
  [image distribution requirements](orca_ade/licenses/README.md#before-distributing-a-prebuilt-image)
  first. Publishing an image does not change how Supervisor installs this app.
