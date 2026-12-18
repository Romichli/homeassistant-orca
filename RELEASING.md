# Releasing Orca ADE for Home Assistant

## Development

Run the [local checks](AGENTS.md#local-checks) with Python 3, PyYAML, Git,
Bash, jq, ShellCheck and actionlint. Run `python3 scripts/update_upstream.py --verify`
to check the version pins. Run container smoke tests only in disposable
containers. See [repository conventions](AGENTS.md) before changing settings.

## Before making the repository public

- Obtain the owner's explicit approval for the visibility change. Keep the
  repository private until then. Check Git history, Actions logs, artifacts,
  issues and pull requests for private data. Revoke exposed credentials at
  the provider before publishing anything affected.
- Check the default branch, issue forms, security contact and workflow
  permissions. Review [GitHub's visibility change effects](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility).
  Enable private vulnerability reporting once the repository is eligible.
- Check the repository description and topics. Keep default workflow
  permissions read-only and workflow approval of pull requests disabled.
  When [branch rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)
  are available, block deletion and force pushes on `main`. Check that the
  updater can still push a fast-forward commit and tag and delete its own
  temporary branch before requiring any further protections.
- Keep a working installation and its encrypted backup available. Use a
  separate Home Assistant OS test instance for a clean install. Repository
  URLs determine app IDs, so switching URLs can produce a separate app
  with its own data. Keep credentials out of repository URLs.

## First release and app-only revisions

1. Check the version and working tree on the exact commit you intend to
   release. The first release can use the existing tested revision. For new
   app changes, increment the revision and update the changelog and badge.

   ```bash
   git status --short --branch
   git rev-parse HEAD
   python3 scripts/update_upstream.py --verify
   ```

2. Check that the commit is on the default branch and **Validate** succeeded
   for that exact SHA. Require lint, regression tests and both architecture
   builds, including startup with and without pairing. Check that the tag
   and release do not already exist. Never move an existing release tag.
3. After the approved visibility change, verify anonymous access to the
   repository. On the test instance use both README buttons in order.
   Confirm that Supervisor builds locally, the app starts, the terminal
   works and the intended client can pair. Turn off startup pairing, restart
   the app and verify the paired client reconnects. Keep logs private.
4. With release approval, create a GitHub Release from the tested commit.
   Use the tag `v<app-version>` and the title `Orca ADE <app-version>`.
   Confirm the tag points to the exact SHA. For the first release include a
   short description, the [installation instructions](README.md#install),
   [permissions](README.md#security) and [user guide](orca_ade/DOCS.md).
   For later revisions use the matching [changelog](orca_ade/CHANGELOG.md)
   section. Verify the tag and release page after publishing.

## Automated upstream releases

The [updater](.github/workflows/auto-update.yaml) runs only for a newer
Orca version and resets the revision to `-1`. Its publication job pushes a
tested commit to main, creates a tag and deletes the temporary branch in
one atomic push. Review branch or tag rules for compatibility with that
push. A rule requiring pull requests on main would require a change to this
workflow.

## Checks and retries

- `validate.yaml` runs offline regression tests, linters, manifest checks,
  image builds and entrypoint smoke tests on amd64 and arm64. Tests wait for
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
