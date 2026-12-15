FROM python:3.12-slim

WORKDIR /app

# Install curl for healthcheck
RUN apt-get update && apt-get install -y \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install dependencies only (not the package itself).
# Pinned exact so a rebuild (this layer is GHA-cached; a cache miss re-resolves) can't pull a new
# fastmcp/wafer/starlette that silently changes behavior. Keep in sync with pyproject.toml.
RUN pip install --no-cache-dir \
    "mcp==1.30.0" \
    "fastmcp==3.4.3" \
    "wafer-py==0.7.21" \
    "wreq==0.13.0" \
    "httpx==0.28.1" \
    "uvicorn[standard]==0.40.0" \
    "starlette==1.3.1" \
    "pydantic==2.12.5" \
    "pyyaml==6.0.3"

# Non-root runtime user, created before anything is put in /app so every file gets its owner in the
# layer that creates it. Never `chown -R /app` after the DB builds: that rewrites every file into a
# new layer and stored the ~1.1 GB of DBs twice. /app holds only these empty dirs at this point.
# /app/data must stay writable by appuser: SQLite creates -wal/-shm files next to each DB on open.
# /app/cache: docker-compose mounts a named volume here, and a new volume copies this dir's owner.
RUN adduser --disabled-password --gecos "" appuser \
    && mkdir -p /app/data/history /app/data/wafer/cookies /app/cache \
    && chown -R appuser:appuser /app

# Copy application code (preserve src/ structure for path resolution)
COPY --chown=appuser:appuser src/ /app/src/

# Copy pyproject.toml for version info
COPY --chown=appuser:appuser pyproject.toml /app/

# Copy component metadata; raw catalog data is mounted only during the build.
COPY --chown=appuser:appuser data/manifest.json /app/data/
COPY --chown=appuser:appuser data/subcategories.json /app/data/

# Copy database build script and parsers module
COPY --chown=appuser:appuser scripts/build_database.py /app/scripts/
COPY --chown=appuser:appuser scripts/usage_report.py /app/scripts/

# Build the SQLite databases at image build time. The catalog (data/catalog/, ~350 MB uncompressed,
# plus price_tiers.tsv.gz when docker-build.yml could download it: it isn't in git, and without it
# the database has the 1-piece prices only) and the EasyEDA seed CSVs (data/easyeda/: footprints.csv
# from scripts/build_easyeda_seed.py, pads.csv from scripts/build_easyeda_pads.py; the folder, so a missing pads.csv just builds an empty table) are
# mounted for this step only: they're loaded into components.db, so none of them ships in the image. --mount needs
# BuildKit (the default builder since Docker 23, and what Compose v2 and buildx use).
# The builds run as root because a bind mount keeps the checkout's file mode (a umask 027/077
# checkout makes the seed unreadable to appuser); each RUN hands its DB to appuser itself, which
# costs nothing because the file is new in that layer. -B: no root-owned .pyc in /app/src.
RUN --mount=type=bind,source=data/easyeda,target=/app/data/easyeda \
    --mount=type=bind,source=data/catalog,target=/app/data/catalog \
    python -B scripts/build_database.py --data-dir /app/data --output /app/data/components.db \
    && chown appuser:appuser /app/data/components.db

# Build stock history database without shipping the raw history files.
COPY --chown=appuser:appuser scripts/build_history_db.py /app/scripts/
RUN --mount=type=bind,source=data/history,target=/app/data/history \
    python scripts/build_history_db.py --data-dir /app/data --output /app/data/stock_history.db \
    && chown appuser:appuser /app/data/stock_history.db

RUN --mount=type=bind,source=data/history,target=/tmp/history \
    if [ -f /tmp/history/build/catalog_history.db ]; then \
        install -D -m 0444 /tmp/history/build/catalog_history.db /app/data/history/build/catalog_history.db \
        || echo "Catalog history not installed"; \
    fi

# Build sensor database from scraped sensor JSON data
COPY --chown=appuser:appuser data/sensors/ /app/data/sensors/
COPY --chown=appuser:appuser scripts/build_sensor_db.py /app/scripts/
RUN python scripts/build_sensor_db.py --data-dir /app/data --output /app/data/sensor.db --quiet \
    && chown appuser:appuser /app/data/sensor.db

# Build boards database from parsed OSHW YAML schematics
COPY --chown=appuser:appuser data/boards/ /app/data/boards/
COPY --chown=appuser:appuser scripts/build_boards_db.py /app/scripts/
RUN python scripts/build_boards_db.py --data-dir /app/data --output /app/data/boards.db --quiet \
    && chown appuser:appuser /app/data/boards.db

# Copy design rules (served markdown only, not raw sources)
COPY --chown=appuser:appuser data/design-rules/rules/ /app/data/design-rules/rules/

# OpenAI's published ChatGPT connector addresses, for the AI platforms' higher per-address rate limit
# (platform_ranges.py). docker-build.yml replaces the committed copy with a fresh, checked download
# before the build; after the database builds, so a changed list doesn't rebuild them.
COPY --chown=appuser:appuser data/platform_ranges/ /app/data/platform_ranges/

# Add src to Python path
ENV PYTHONPATH=/app/src
ENV PYTHONUNBUFFERED=1
ENV HTTP_HOST=0.0.0.0
ENV HTTP_PORT=8080
ENV RATE_LIMIT_REQUESTS=300

# EasyEDA footprint answers, Mouser/DigiKey answers and lifecycle readings, and Mouser/DigiKey daily
# request counts that survive restarts (dir created and owned by appuser above).
ENV EASYEDA_STORE_PATH=/app/cache/easyeda.db
ENV CSE_STORE_PATH=/app/cache/cse.db
ENV DISTRIBUTOR_STORE_PATH=/app/cache/distributor.db
ENV DISTRIBUTOR_QUOTA_PATH=/app/cache/distributor_quota.json
ENV USAGE_STATS_PATH=/app/cache/usage_stats.json
ENV LOG_PATH=/app/cache/logs/application.log
ENV CALL_LOG_DIR=/app/cache/call-log

# Run as non-root user
USER appuser

RUN --mount=type=bind,target=/tmp/context \
    timeout 600 python -B /tmp/context/scripts/build_site.py --db /app/data/components.db \
        --history /tmp/context/data/part_observations.json --output /app/site/parts \
    || { echo "Catalog pages not built"; rm -rf /app/site/parts; }

EXPOSE 8080

# 30s start period for server initialization
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

CMD ["python", "-m", "pcbparts_mcp.server"]
