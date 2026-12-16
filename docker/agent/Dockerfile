# check=skip=InvalidDefaultArgInFrom
# Base images have no defaults on purpose: scripts/agent-container passes them
# from src/ki_dev/tool-versions.json, the single source for all versions.
ARG NODE_IMAGE
ARG PYTHON_IMAGE
FROM ${NODE_IMAGE} AS node
FROM ${PYTHON_IMAGE}
# Version ARGs are declared right before their step, ordered from rarely to
# frequently changed, so a version bump only rebuilds the layers after it.
ARG AGENT_UID=1000
ARG AGENT_GID=1000
ARG TARGETARCH
ENV RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/usr/local/cargo
RUN apt-get update && apt-get install -y --no-install-recommends curl ripgrep tini lsof git-filter-repo jq \
    && rm -rf /var/lib/apt/lists/*
# The build host may be arm64; a hardcoded x86_64 rustup-init dies under qemu
# because the arm64 rootfs has no /lib64/ld-linux-x86-64.so.2.
ARG RUSTUP_VERSION
ARG RUST_VERSION
RUN case "${TARGETARCH:-$(dpkg --print-architecture)}" in \
        amd64) rust_arch=x86_64-unknown-linux-gnu ;; \
        arm64) rust_arch=aarch64-unknown-linux-gnu ;; \
        *) echo "unsupported architecture" >&2; exit 1 ;; \
    esac \
    && curl -fsSLO "https://static.rust-lang.org/rustup/archive/${RUSTUP_VERSION}/${rust_arch}/rustup-init" \
    && curl -fsSLO "https://static.rust-lang.org/rustup/archive/${RUSTUP_VERSION}/${rust_arch}/rustup-init.sha256" \
    && sha256sum -c rustup-init.sha256 \
    && chmod +x rustup-init && ./rustup-init -y --profile minimal --default-toolchain "${RUST_VERSION}" \
    && rm rustup-init* \
    && chown -R ${AGENT_UID}:${AGENT_GID} "$RUSTUP_HOME" "$CARGO_HOME"
# Keep the Dolt CLI version aligned with the engine embedded in bd.
ARG DOLT_VERSION
RUN arch="${TARGETARCH:-$(dpkg --print-architecture)}" \
    && curl -fsSL "https://github.com/dolthub/dolt/releases/download/v${DOLT_VERSION}/dolt-linux-${arch}.tar.gz" \
        -o /tmp/dolt.tar.gz \
    && tar -xzf /tmp/dolt.tar.gz -C /tmp \
    && install -m 0755 "/tmp/dolt-linux-${arch}/bin/dolt" /usr/local/bin/dolt \
    && rm -rf /tmp/dolt.tar.gz "/tmp/dolt-linux-${arch}"
# Go toolchain for the bd build below and for work on the beads fork, which a
# mount file binds like any other repo. Go matches the toolchain line in the
# fork's go.mod; golangci-lint matches its CI.
# golangci-lint is built from source so it knows the go.mod language version.
ARG GO_VERSION
ARG GO_SHA256_AMD64
ARG GO_SHA256_ARM64
ARG GOLANGCI_LINT_VERSION
# Cache mounts keep Go modules and build cache across builds, outside the image.
RUN --mount=type=cache,target=/tmp/gopath/pkg/mod \
    --mount=type=cache,target=/tmp/gocache \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}" \
    && case "$arch" in \
        amd64) go_sha="${GO_SHA256_AMD64}" ;; \
        arm64) go_sha="${GO_SHA256_ARM64}" ;; \
        *) echo "unsupported architecture" >&2; exit 1 ;; \
    esac \
    && curl -fsSL "https://dl.google.com/go/go${GO_VERSION}.linux-${arch}.tar.gz" -o /tmp/go.tar.gz \
    && echo "${go_sha}  /tmp/go.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/go.tar.gz -C /usr/local \
    && rm /tmp/go.tar.gz \
    && GOBIN=/usr/local/bin GOPATH=/tmp/gopath GOCACHE=/tmp/gocache GOTOOLCHAIN=local \
        /usr/local/go/bin/go install "github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v${GOLANGCI_LINT_VERSION}"
ARG BD_VERSION
ARG BD_REPOSITORY
ARG BD_COMMIT
RUN --mount=type=cache,target=/tmp/gopath/pkg/mod \
    --mount=type=cache,target=/tmp/gocache \
    test -n "${BD_VERSION}" \
    && mkdir /tmp/beads-source \
    && cd /tmp/beads-source \
    && git init --quiet \
    && git fetch --depth=1 "${BD_REPOSITORY}" "${BD_COMMIT}" \
    && git checkout --quiet --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$BD_COMMIT" \
    && build="$(printf '%.7s' "$BD_COMMIT")" \
    && GOPATH=/tmp/gopath GOCACHE=/tmp/gocache GOTOOLCHAIN=local CGO_ENABLED=1 \
        /usr/local/go/bin/go build -tags gms_pure_go \
        -ldflags "-X main.Build=${build} -X main.Commit=${BD_COMMIT}" \
        -o /usr/local/bin/bd ./cmd/bd \
    && cd / && rm -rf /tmp/beads-source
LABEL ki-dev.bd-commit=${BD_COMMIT}
RUN (getent group ${AGENT_GID} || groupadd -g ${AGENT_GID} agent) \
    && useradd -m -u ${AGENT_UID} -g ${AGENT_GID} -s /bin/bash agent
# Agent CLIs change most often, so they come last among the tool layers.
# Only the npm-managed files are handed to the agent user, not dolt/bd/golangci-lint.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
ARG CODEX_VERSION
ARG CLAUDE_VERSION
# Package caches live in the BuildKit builder, one id per package manager;
# they never enter the image and are not visible at container runtime.
RUN --mount=type=cache,id=npm,target=/root/.npm,sharing=locked \
    ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && npm install -g @openai/codex@${CODEX_VERSION} @anthropic-ai/claude-code@${CLAUDE_VERSION} \
    && chown -R ${AGENT_UID}:${AGENT_GID} /usr/local/lib/node_modules \
    && chown ${AGENT_UID}:${AGENT_GID} /usr/local/bin \
    && chown -h ${AGENT_UID}:${AGENT_GID} /usr/local/bin/node /usr/local/bin/npm \
        /usr/local/bin/codex /usr/local/bin/claude
# Nur die Abhängigkeiten von ki-dev (requirements.txt aus pyproject.toml,
# erzeugt von ki_dev.agent_image_sources); ki_dev selbst bindet der
# Launcher ein.
COPY requirements.txt /opt/requirements.txt
RUN --mount=type=cache,id=pip,target=/root/.cache/pip,sharing=locked \
    python -m venv /opt/venv \
    && /opt/venv/bin/pip install -r /opt/requirements.txt \
    && mkdir -p /workspace /home/agent/.claude /home/agent/.codex /home/agent/.gemini \
    && chown -R ${AGENT_UID}:${AGENT_GID} /workspace /opt/venv /home/agent
# Bind targets of the download caches (compose.yaml) and the parent of the
# transcripts mount (compose.transcripts.yaml). Created here so a fresh
# home (--fresh) does not get root-owned parents from Docker.
RUN mkdir -p /home/agent/.npm /home/agent/.cache/pip /home/agent/.cache/go-build \
        /home/agent/go/pkg/mod /home/agent/go/bin /home/agent/.local/share/ki-dev \
    && chown -R ${AGENT_UID}:${AGENT_GID} /home/agent
# access/ and model/ are bind targets; generated/ stays container-only.
RUN mkdir -p /opt/agent-settings/access /opt/agent-settings/model \
        /opt/agent-settings/generated \
    && chown ${AGENT_UID}:${AGENT_GID} /opt/agent-settings/generated \
    && chmod 700 /opt/agent-settings/generated
# Empty, agent-owned slots: each repo dependency volume is also mounted on one
# slot, so Docker copies this owner into a new volume instead of leaving it to
# root. The slot count is SEED_SLOTS in src/ki_dev/agent_dev_volumes.py.
RUN for slot in 0 1 2 3 4 5 6 7; do mkdir -p "/opt/agent-volume-seed/$slot"; done \
    && chown -R ${AGENT_UID}:${AGENT_GID} /opt/agent-volume-seed
COPY docker/agent/agent_cli.py /opt/agent-bin/agent_cli.py
COPY docker/agent/entrypoint.sh /usr/local/bin/agent-entrypoint
COPY docker/agent/profile-path.sh /etc/profile.d/ki-dev-agent-path.sh
COPY docker/agent/ki-dev /opt/agent-bin/ki-dev
RUN chmod +x /usr/local/bin/agent-entrypoint /opt/agent-bin/agent_cli.py \
        /opt/agent-bin/ki-dev \
    && ln -s agent_cli.py /opt/agent-bin/codex \
    && ln -s agent_cli.py /opt/agent-bin/claude
# Nach jedem Build entfernt scripts/agent-container namenlose Vorgänger mit
# diesem Label; erst hier, damit es den Layer-Cache davor nicht berührt.
# Abhängigkeits-Hash der requirements.txt; check-image vergleicht ihn mit
# dem eingebundenen ki_dev. Erst hier deklariert, damit er den Layer-Cache
# davor nicht berührt.
ARG AGENT_DEPS
LABEL ki-dev.image=agent \
    ki-dev.deps=${AGENT_DEPS}
ENV HOME=/home/agent \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/agent-bin:/opt/venv/bin:/usr/local/cargo/bin:/usr/local/go/bin:/home/agent/go/bin:/usr/local/bin:/usr/bin:/bin \
    GOTOOLCHAIN=local \
    KI_DEV_AGENT_CONTAINER=1
USER agent
WORKDIR /workspace
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/agent-entrypoint"]
CMD ["bash"]
