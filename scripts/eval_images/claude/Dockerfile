# The agent image of the `claude` profile in scripts/eval_harnesses.json.
#   docker build -t quenching-eval-claude scripts/eval_images/claude
# No credential is ever a build argument or a layer: it arrives by name at run time (entrypoint.py).
FROM node:22-bookworm-slim AS claude
ARG CLAUDE_CODE_VERSION=2.1.347
RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" && cp -L "$(command -v claude)" /claude

FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git jq procps ripgrep \
    && rm -rf /var/lib/apt/lists/*
COPY --from=claude --chmod=755 /claude /usr/local/bin/claude
COPY --chmod=755 entrypoint.py /usr/local/bin/eval-entrypoint
# Compared runs need the same harness: the version above is the one that runs.
ENV DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
ENTRYPOINT ["/usr/local/bin/eval-entrypoint"]
