# syntax=docker/dockerfile:1.7
#
# PGE deploy image. Single-stage; small enough that multi-stage isn't worth
# the complexity at this size.
#
# Build phases:
# 1. install deps (cached when only source changes)
# 2. install the project itself
# 3. bake a seed DB into the image -- ~535 Politician nodes from the
#    public congress-legislators YAML, no API key required. The container
#    can serve real data the moment it boots.

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# 1. deps only -- rebuilds only when pyproject.toml / uv.lock change.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

# 2. source + project install.
COPY src ./src
COPY seeds ./seeds
RUN uv sync --frozen --no-dev

# 3. bake the seed DB. Needs network for two downloads (both unauthenticated):
#    - legislators YAML (~2 MB) from raw.githubusercontent.com -- gives us
#      ~535 Politician nodes plus the bioguide<->FEC id bridge.
#    - FEC bulk PAC->candidate file (~50 MB compressed) from fec.gov -- gives
#      us real Donation edges from major corporate PACs to those politicians.
#    - roll-call votes (~1,700 small XML files) from clerk.house.gov and
#      www.senate.gov -- gives us every member's vote for the 119th Congress.
#    - the Open States people archive (~20 MB) from github.com -- governors,
#      statewide officers, state legislators and mayors.
# If the build is offline, this step fails loudly. Comment out the second
# RUN if you want a politicians-only deploy.
RUN mkdir -p /app/data/ref /app/data/fec_bulk && \
    uv run pge db init --path /app/data/pge.db && \
    uv run pge ingest congress --entity bootstrap \
        --legislators-cache /app/data/ref \
        --path /app/data/pge.db && \
    (uv run pge ingest fec --entity bulk-pas2 --cycle 2024 \
        --path /app/data/pge.db \
     || echo "[build] bulk-pas2 ingest failed; continuing with politicians-only seed") && \
    (uv run pge ingest votes --year 2025 --path /app/data/pge.db \
        --legislators-cache /app/data/ref --cache /app/data/votes && \
     uv run pge ingest votes --year 2026 --path /app/data/pge.db \
        --legislators-cache /app/data/ref --cache /app/data/votes \
     || echo "[build] votes ingest failed; continuing without roll-call votes") && \
    (uv run pge ingest bills --path /app/data/pge.db --cache /app/data/bills \
     || echo "[build] bills ingest failed; continuing without bill descriptions") && \
    (uv run pge ingest news --path /app/data/pge.db \
     || echo "[build] news ingest failed; continuing without news mentions") && \
    (uv run pge ingest disclosures --path /app/data/pge.db \
     || echo "[build] disclosures ingest failed; continuing without trades and holdings") && \
    (uv run pge ingest officials --path /app/data/pge.db --cache /app/data/openstates \
     || echo "[build] officials ingest failed; continuing without state/local officials") && \
    (uv run pge ingest campaigns --cycle 2024 --path /app/data/pge.db \
        --legislators-cache /app/data/ref --cache /app/data/fec_bulk && \
     uv run pge ingest campaigns --cycle 2026 --path /app/data/pge.db \
        --legislators-cache /app/data/ref --cache /app/data/fec_bulk \
     || echo "[build] campaigns ingest failed; continuing without campaign finance") && \
    (uv run pge ingest donors --cycle 2024 --path /app/data/pge.db && \
     uv run pge ingest donors --cycle 2026 --path /app/data/pge.db \
     || echo "[build] donors ingest failed; continuing without big donors") && \
    (uv run pge ingest companies --cycle 2024 --path /app/data/pge.db && \
     uv run pge ingest companies --cycle 2026 --path /app/data/pge.db \
     || echo "[build] companies ingest failed; continuing without company giving") && \
    (uv run pge ingest elections --path /app/data/pge.db --cache /app/data/elections \
     || echo "[build] elections ingest failed; continuing without presidential history") && \
    rm -rf /app/data/fec_bulk /app/data/bills /app/data/votes /app/data/openstates /app/data/elections

COPY scripts/entrypoint.sh /app/scripts/entrypoint.sh
RUN chmod +x /app/scripts/entrypoint.sh

# Runtime: SQLite lives on a Fly volume mounted at /data. PGE_DB_PATH is
# honored by both the API factory (pge.api.app.create_app) and the CLI.
ENV PGE_DB_PATH=/data/pge.db

EXPOSE 8080

CMD ["/app/scripts/entrypoint.sh"]
