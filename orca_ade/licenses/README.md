# Orca ADE licensing and upstream notices

This independently maintained Home Assistant app uses the [MIT license](LICENSE)
for its own code. Each third-party component keeps its own terms. This project
does not represent or claim endorsement by the vendors or the Open Home
Foundation. Names identify compatible software. The app supplies no provider
account, subscription, API credit or service license.

## In the container image

The installed copy of this directory is `/usr/share/doc/orca-ade/`.
[Home Assistant CLI 6.1.1](https://github.com/home-assistant/cli/tree/6.1.1)
is downloaded unmodified at build time. Its release root contains an
[Apache 2.0 license](Apache-2.0). Both pinned Linux binaries report these
Go components. The module archives were checked against the embedded module
checksums and the release's [go.sum](https://github.com/home-assistant/cli/blob/6.1.1/go.sum).

| Component | Version | License and notices |
|---|---|---|
| Go runtime and standard library | 1.26.11 | [Go license](Go-LICENSE) |
| github.com/spf13/cobra | v1.10.2 | [Apache 2.0](cobra-LICENSE) |
| github.com/spf13/pflag | v1.0.10 | [BSD terms](pflag-LICENSE) |
| go.yaml.in/yaml/v3 | v3.0.6 | [MIT and Apache terms](yaml-LICENSE), [NOTICE](yaml-NOTICE), [Apache 2.0](Apache-2.0) |
| golang.org/x/sys | v0.48.0 | [Go license](Go-LICENSE), [patent grant](Go-PATENTS) |
| golang.org/x/term | v0.46.0 | [Go license](Go-LICENSE), [patent grant](Go-PATENTS) |

The image starts from [Node.js on Debian](https://github.com/nodejs/docker-node).
See `/usr/local/LICENSE` for Node.js, `/usr/local/lib/node_modules/npm/LICENSE`
for npm, and package-specific licenses in the installed dependency trees.
Debian package notices live in `/usr/share/doc/<package>/copyright`. Common
license texts are in `/usr/share/common-licenses/`. The image build generates
`debian-packages.tsv` here with installed binary and source package versions.
A package inventory does not include the corresponding source code.

## Downloaded on the user's host

Orca, agent CLIs and Pi extensions are downloaded at runtime. The app image
contains installation scripts. It does not contain these programs. CI installs
Orca only in a disposable smoke-test container.

[Orca](https://github.com/stablyai/orca) is copyright Lovecast Inc. (Stably AI).
The server download retains its own `LICENSE` at `/data/orca-server/LICENSE`.
[Orca-MIT](Orca-MIT) is the copy reviewed with version 1.4.313. A change to
that file in a candidate release triggers review during the smoke test.
[Orca online services](https://orca.dev/terms) and AI providers have their own
terms, including for accounts and Relay.

The following entries describe the direct npm packages requested by the
app's installer. A package's license declaration does not cover every
transitive dependency, native binary or hosted service.

| npm package | Version | Declared license or terms |
|---|---|---|
| [opencode-ai](https://github.com/anomalyco/opencode) | 1.19.6 | MIT |
| [@earendil-works/pi-coding-agent](https://github.com/earendil-works/pi) | 1.10.0 | MIT |
| [@anthropic-ai/claude-code](https://code.claude.com/docs/en/legal-and-compliance) | 2.1.352 | Anthropic terms, all rights reserved |
| [@openai/codex](https://github.com/openai/codex/blob/main/LICENSE) | 0.178.0 | Apache-2.0 |
| [@deepseek-ai/dsh](https://github.com/deepseek-ai/deepseek-harness) | 0.3.0-rc.3 | MIT |
| [@juicesharp/rpiv-todo](https://github.com/juicesharp/rpiv-mono) | 2.16.0 | MIT |
| [@juicesharp/rpiv-ask-user-question](https://github.com/juicesharp/rpiv-mono) | 2.16.0 | MIT |
| [pi-subagents](https://github.com/nicobailon/pi-subagents) | 0.90.0 | MIT |
| [pi-provider-litellm](https://github.com/balcsida/pi-provider-litellm) | 5.0.0 | MIT |
| [pi-web-access](https://github.com/nicobailon/pi-web-access) | 0.49.0 | MIT |

Claude Code is optional for new installs. Each user signs in directly with
their own credentials. The app downloads the published package from npm
and leaves its code and authentication methods intact. Anyone offering a
product or service that preinstalls or runs Claude Code should first review
[Anthropic's conditions](https://code.claude.com/docs/en/legal-and-compliance)
and the [Commercial Terms](https://www.anthropic.com/legal/commercial-terms).
Making installation optional does not waive those conditions.

## Before distributing a prebuilt image

For each architecture and digest, verify the final image inventory against
the notices, including base layers and bundled dependencies. Preserve licenses,
copyright notices and required attribution. Collect the matching source and
build materials for packages that require them and make them available under
the applicable terms. Keep the download instructions with the release.
See [Debian's distribution guidance](https://www.debian.org/CD/vendors/legal)
and the [Apache license](https://www.apache.org/licenses/LICENSE-2.0).
An SBOM helps with this review. A link to this wrapper's repository alone
does not provide the source for the packages in the image.
