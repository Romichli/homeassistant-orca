ARG BUILD_FROM=node:26-bookworm-slim@sha256:91800df00693b328158b9ed5ed77eb28d63afdba500fed37789eed57dc17e214
FROM ${BUILD_FROM}
# ARG must be re-declared AFTER FROM, otherwise it is empty inside the stage.
ARG ORCA_VERSION=1.4.323

# Orca's server-only bundle (orcad + embedded Node + orca-ide CLI) only needs
# glibc >= 2.28. Include the X11 and GTK dependencies for optional browsing.
# Only enabled installations fetch the Electron application at runtime.
# bubblewrap: Codex uses bwrap as its sandbox.
# gh: GitHub CLI. iproute2: smoke test network detection. ha: Home Assistant CLI.
# Reject base images whose npm would silently ignore the strict policy.
RUN npm config get strict-allow-scripts | grep -Ex 'true|false'

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl jq tar xz-utils bubblewrap \
      git openssh-client gh iproute2 \
      procps ripgrep less nano vim-tiny \
      libgtk-3-0 libnotify4 libnss3 libxss1 libxtst6 libasound2 libgbm1 libdrm2 \
      libxkbcommon0 libxshmfence1 libx11-xcb1 libsecret-1-0 libatspi2.0-0 \
      xvfb xauth fonts-liberation util-linux \
      python3 make g++ tini coreutils \
 && rm -rf /var/lib/apt/lists/*

# Home Assistant CLI: pinned version + sha256 (no moving 'latest').
RUN set -eu; \
    case "$(uname -m)" in \
      x86_64|amd64)  HA_ARCH=amd64;   HA_VERSION=6.2.0; HA_SHA=ab21ef90a4f3b1f3425a81f10555b87cb94aa6ddc00651924af02f82dd0898a6 ;; \
      aarch64|arm64) HA_ARCH=aarch64; HA_VERSION=6.2.0; HA_SHA=3ab09aeb4d11b359759ce298133de509eeba7e8a02193256652c3e1d6934480f ;; \
      *) echo "unsupported arch $(uname -m)" >&2; exit 1 ;; \
    esac; \
    curl -fsSL --retry 3 --connect-timeout 15 --max-time 600 \
      -o /usr/local/bin/ha \
      "https://github.com/home-assistant/cli/releases/download/${HA_VERSION}/ha_${HA_ARCH}"; \
    echo "${HA_SHA}  /usr/local/bin/ha" | sha256sum --check -; \
    chmod +x /usr/local/bin/ha

ENV LANG=C.UTF-8 \
    ORCA_DEFAULT_VERSION=${ORCA_VERSION} \
    HOME=/data/orca \
    NPM_CONFIG_PREFIX=/data/orca/.npm-global \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# Preserve notices for this wrapper and the HA CLI, plus the exact Debian
# binary and source package versions for the image distribution review.
COPY licenses/ /usr/share/doc/orca-ade/
RUN set -eu; \
    test -s /usr/local/LICENSE; \
    test -s /usr/local/lib/node_modules/npm/LICENSE; \
    test -s /usr/share/doc/orca-ade/yaml-NOTICE; \
    dpkg-query -W -f='${db:Status-Status}\t${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' > /tmp/orca-packages; \
    awk -F '\t' '$1 == "installed" {print $2 "\t" $3 "\t" $4 "\t" $5}' /tmp/orca-packages \
      > /usr/share/doc/orca-ade/debian-packages.tsv; \
    test -s /usr/share/doc/orca-ade/debian-packages.tsv; \
    rm /tmp/orca-packages

# HA skill, base instructions, /config seed and the smoke test.
COPY ha /opt/orca-ha
COPY scripts /opt/orca-ha/scripts
RUN chmod 755 /opt/orca-ha /opt/orca-ha/scripts/*.sh \
 && install -m 755 /opt/orca-ha/scripts/browser_check.py /usr/local/bin/orca-browser-check \
 && cc -O2 -Wall -Wextra -Werror -o /opt/orca-ha/browser-launcher /opt/orca-ha/scripts/browser-launcher.c

COPY run.sh /run.sh
# Production review reads the server-only checksum file from the candidate.
# Upstream smoke builds supply both sets of proposed pins in that file.
COPY orca-checksums.json /tmp/server-pins.json
RUN jq -e --arg version "$ORCA_DEFAULT_VERSION" \
    --arg browser_amd64 e9b9db343f5525df75d24fc2326b7e3f76b7d1ff217e8e751425b681b4f64968 \
    --arg browser_arm64 4e036f89342b7c4029c02fa403de4692f69a41ed6e3f063c2321aa390f866598 \
    'select(.version == $version) | .browser //= {amd64: $browser_amd64, arm64: $browser_arm64}' \
    /tmp/server-pins.json > /orca-checksums.json
COPY install-orca.sh /install-orca.sh
RUN chmod +x /run.sh /install-orca.sh

EXPOSE 6768
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD [ "/run.sh" ]
