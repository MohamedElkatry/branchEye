# BranchEye AI service. Build context is ai/:  docker build -t brancheye-ai .
# Dependencies come only from uv.lock (ADR-0001); `--locked` fails the build if the lock and pyproject.toml disagree.
# INSTALL_ML=false builds an image WITHOUT the ml extra; CI uses it to prove /internal/health answers 503.
# INSTALL_FOUNDATION=true (default, with INSTALL_ML) adds the foundation extra (CPU torch, Chronos-3, TiRex-2) and
# bakes their weights, at the revisions pinned in engines/forecast/foundation.py, into the image at build time:
# the container runs with HF_HUB_OFFLINE=1 and never calls Hugging Face.
ARG BASE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Stage 1: the source with normalised modes. COPY keeps the host's file modes, and a working copy can hold
# 600 files, which the non-root user could not read. Here every file becomes world-readable and no file is
# writable by anyone but root, whatever the host modes were.
FROM ${BASE} AS source
COPY . /src
RUN chmod -R u=rwX,go=rX /src

# Stage 2: the runtime image.
FROM ${BASE}
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv

# LightGBM's wheel links against the system OpenMP runtime (libgomp.so.1), which the slim base lacks; without it
# `import lightgbm` fails with OSError and the forecast engine cannot run. (scikit-learn bundles its own copy.)
# Not version-pinned: the Debian release comes from the digest-pinned base, and trivy scans the result.
# `upgrade` applies Debian security fixes newer than the base image (on 16 Dec 2026 the newest python:3.12-slim
# still had 11 fixable HIGH CVEs: glibc, openssl, zstd, shadow). CI's trivy gate fails on any that remain.
# hadolint ignore=DL3008,DL3005
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

ARG INSTALL_ML=true
ARG INSTALL_FOUNDATION=true
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    HF_HOME=/opt/hf \
    TORCHDYNAMO_DISABLE=1 \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /srv

# TORCHDYNAMO_DISABLE: TiRex-2 calls torch.compile, which needs a C++ compiler the slim image lacks; eager mode gives
# the same forecasts (checked to 4 decimals on 17 Dec 2026).
# Third-party packages first, as a cached layer (only re-run when pyproject.toml or uv.lock change).
COPY --from=source /src/pyproject.toml /src/uv.lock ./
# EXTRAS is "--extra ml [--extra foundation]" or empty; word splitting is intended.
# hadolint ignore=SC2086
RUN EXTRAS=""; \
    if [ "$INSTALL_ML" = "true" ]; then EXTRAS="--extra ml"; \
        if [ "$INSTALL_FOUNDATION" = "true" ]; then EXTRAS="$EXTRAS --extra foundation"; fi; \
    fi; \
    uv sync --locked --no-dev --no-install-project $EXTRAS

# Foundation weights: their own layer, rebuilt only when the pinned revisions (foundation.py) change. The one build
# step that talks to Hugging Face; read-only for the app user.
COPY --from=source /src/scripts/fetch_foundation_weights.py /src/engines/forecast/foundation.py /tmp/weights/
RUN if [ "$INSTALL_ML" = "true" ] && [ "$INSTALL_FOUNDATION" = "true" ]; then \
        python /tmp/weights/fetch_foundation_weights.py /tmp/weights/foundation.py \
        && chmod -R go=rX "$HF_HOME"; \
    fi \
    && rm -rf /tmp/weights

# The service itself: owned by root, readable by all, writable only by root. .dockerignore keeps local
# environments, caches and Kaggle data out of the context.
COPY --from=source /src /srv
# hadolint ignore=SC2086
RUN EXTRAS=""; \
    if [ "$INSTALL_ML" = "true" ]; then EXTRAS="--extra ml"; \
        if [ "$INSTALL_FOUNDATION" = "true" ]; then EXTRAS="$EXTRAS --extra foundation"; fi; \
    fi; \
    uv sync --locked --no-dev $EXTRAS \
    && if [ "$INSTALL_ML" = "true" ] && [ "$INSTALL_FOUNDATION" = "true" ]; then \
        HF_HUB_OFFLINE=1 python -m scripts.fetch_foundation_weights --check-offline; \
    fi \
    && useradd --system --uid 10001 --no-create-home --home-dir /srv app \
    && mkdir -p /srv/.cache \
    && chown app /srv/.cache

# Production never reaches Hugging Face: the weights above are all the foundation models may use.
ENV BE_ENVIRONMENT=prod \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1
USER 10001
EXPOSE 8000
# Unhealthy while /internal/health answers 503 (an engine's packages are missing or cannot load).
# The first check imports the ML packages, hence the generous timeout.
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/internal/health', timeout=9).status != 200)"]
# One process per container: runs are queued in it one at a time (app/runs.py, C-026); without --workers, uvicorn
# would start $WEB_CONCURRENCY processes, each with its own queue, and runs would go side by side.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
