# Orca ADE licensing and upstream notices

This independently maintained Home Assistant app uses the [MIT license](LICENSE)
for its own code. Each third-party component keeps its own terms. This project
does not represent or claim endorsement by the vendors or the Open Home
Foundation. Names identify compatible software. The app supplies no provider
account, subscription, API credit or service license.

## In the container image

The installed copy of this directory is `/usr/share/doc/orca-ade/`.
[Home Assistant CLI 6.2.0](https://github.com/home-assistant/cli/tree/6.2.0)
is downloaded unmodified at build time. Its release root contains an
[Apache 2.0 license](Apache-2.0). Both pinned Linux binaries report these
Go components. The module archives were checked against the embedded module
checksums and the release's [go.sum](https://github.com/home-assistant/cli/blob/6.2.0/go.sum).

| Component | Version | License and notices |
|---|---|---|
| Go runtime and standard library | 1.26.12 | [Go license](Go-LICENSE) |
| github.com/spf13/cobra | v1.10.2 | [Apache 2.0](cobra-LICENSE) |
| github.com/spf13/pflag | v1.0.10 | [BSD terms](pflag-LICENSE) |
| go.yaml.in/yaml/v3 | v3.0.6 | [MIT and Apache terms](yaml-LICENSE), [NOTICE](yaml-NOTICE), [Apache 2.0](Apache-2.0) |
| golang.org/x/sys | v0.48.0 | [Go license](Go-LICENSE), [patent grant](Go-PATENTS) |
| golang.org/x/term | v0.46.0 | [Go license](Go-LICENSE), [patent grant](Go-PATENTS) |

The [Node.js base image](https://github.com/nodejs/docker-node) retains the
[docker-node entrypoint](https://github.com/nodejs/docker-node/blob/b88a487c8c7dc48b1990f1321fec1b15074b6387/24/bookworm-slim/docker-entrypoint.sh)
under the [MIT license](docker-node-LICENSE). See `/usr/local/LICENSE` for
Node.js and its bundled notices, `/usr/local/lib/node_modules/npm/LICENSE`
for npm (Artistic 2.0), `/usr/local/lib/node_modules/corepack/LICENSE.md`
for Corepack (MIT) and `/opt/yarn-v*/LICENSE` for Yarn Classic (BSD-2-Clause).
Keep the notices in each dependency tree.

### JavaScript bundled with Corepack and Yarn

[JavaScript notices](javascript-notices.txt) lists the third-party code inside
[Corepack 0.37.0](https://github.com/nodejs/corepack/tree/v0.37.0) and
[Yarn Classic 1.22.22](https://github.com/yarnpkg/yarn/tree/v1.22.22).
The inventory covers 14 Corepack and 230 Yarn package versions, including
Yarn's separate copy of `v8-compile-cache.js`. Package names and versions
identify the corresponding npm archives. Shared terms appear once, with
credits and additional conditions next to the relevant packages.

The notices preserve the original MIT credit in `json-schema` 0.2.3's
`lib/validate.js` and include the BSD option from the
[author's subsequent clarification](https://github.com/kriszyp/json-schema/commit/55a6a1bbcd6e425b317dce71dbb36d9733a32716).
For packages that declare a license without shipping its text, the
supplement identifies the author or source contributors where available.

### Additional npm attributions

- [@npmcli/agent 4.0.2](https://github.com/npm/agent/tree/db7852869c74ceb8985d7c36b291a2e7a866741c)
  identifies GitHub Inc. as author and declares ISC. The [ISC text](npm-agent-ISC)
  uses the [SPDX template](https://spdx.org/licenses/ISC.html) with the
  package's author attribution. Upstream supplies no separate license file.
- [@sigstore/verify 3.1.1](https://github.com/sigstore/sigstore-js/tree/c1dc7d4778a450787fc72b083f2490ad02b714c6)
  is copyright 2023 The Sigstore Authors, under [Apache 2.0](Apache-2.0).
- [spdx-license-ids 3.0.23](https://github.com/jslicense/spdx-license-ids/tree/a2a975daf48bbc2afdc8e7c304405b44c656fd53)
  uses [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
- [spdx-exceptions 2.5.0](https://github.com/jslicense/spdx-exceptions.json/blob/3aa64bec339abc6a3eca00c3436aaa7e154b8799/README.md)
  includes SPDX exception identifiers from the Linux Foundation and its
  contributors, copyright 2010–2015, under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).
  Kyle E. Mitchell compiled the list. This app leaves it unchanged.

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
| [@anthropic-ai/claude-code](https://code.claude.com/docs/en/legal-and-compliance) | 2.1.353 | Anthropic terms, all rights reserved |
| [@openai/codex](https://github.com/openai/codex/blob/main/LICENSE) | 0.179.0 | Apache-2.0 |
| [@juicesharp/rpiv-todo](https://github.com/juicesharp/rpiv-mono) | 2.16.0 | MIT |
| [@juicesharp/rpiv-ask-user-question](https://github.com/juicesharp/rpiv-mono) | 2.16.0 | MIT |
| [pi-subagents](https://github.com/nicobailon/pi-subagents) | 0.91.0 | MIT |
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

## Optional browser

When enabled, the app downloads the matching upstream Orca Linux desktop
package from [Orca releases](https://github.com/stablyai/orca/releases).
The package keeps its Electron and Chromium notices in the extracted
`opt/Orca` directory (`LICENSE.electron.txt` and `LICENSES.chromium.html`).
The desktop download is separate from the container image. Debian supplies
the display server, browser libraries and fonts under their respective
package notices in `/usr/share/doc`.

## Local speech recognizer (optional)

When `enable_local_speech` is enabled, the app downloads and installs the
pinned npm packages below at runtime, the same way it installs the agent CLIs.
They are not part of the container image.

- `transcribe-cpp` 0.6.0 (MIT) — TypeScript bindings for transcribe.cpp
  (<https://github.com/handy-computer/transcribe.cpp>).
- `@transcribe-cpp/linux-x64-cpu-vulkan` 0.6.0 (MIT) and
  `@transcribe-cpp/linux-arm64-cpu-vulkan` 0.6.0 (MIT) — prebuilt native
  transcribe.cpp library plus bundled ggml, miniz and Silero VAD notices in the
  package's `licenses/` directory.
- `koffi` 3.5.1 (MIT) — FFI runtime used by the bindings.
- `@koromix/koffi-linux-x64` 3.5.1 (MIT) and
  `@koromix/koffi-linux-arm64` 3.5.1 (MIT) — prebuilt koffi native binding.

Orca downloads model weights from Hugging Face when you select a model in
the mobile app. Each model has its own license. Review its terms before use.
The container image does not include model weights.
