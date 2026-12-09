# syntax=docker/dockerfile:1
# The backend image (P8.04): the API, the background worker and the database updates all
# run from it, each with its own command (see docs/architecture/docker.md).
#
# Build from the repository root, because the image also carries the method's question
# set from docs/methodology:
#
#   docker build -f backend/Dockerfile -t innovaluation-backend .

# ---- dependencies, installed with uv exactly as locked ----
FROM python:3.12-slim-bookworm AS dependencies
COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

# ---- the image that runs ----
FROM python:3.12-slim-bookworm

# WeasyPrint (PDF reports) draws text with Pango and subsets fonts with HarfBuzz. The
# report's own font is bundled with the application, so no font package is needed.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    && rm -rf /var/lib/apt/lists/*

# Never root: the application only writes to its files folder.
RUN useradd --system --uid 10001 --user-group --home-dir /srv app \
    && mkdir -p /srv/files \
    && chown app:app /srv/files

WORKDIR /srv/backend
COPY --from=dependencies /srv/backend/.venv .venv
COPY backend/alembic.ini ./
COPY backend/alembic alembic
COPY backend/config config
COPY backend/app app
# The 12 dimensions, their questions and the book's texts, with every older version beside
# them (dimensions.v<N>.yml), so results made on an earlier version still open. The
# scoring engine refuses to start without the file; the self-check below proves it is
# there and whole, and lists the versions found.
COPY docs/methodology/dimensions*.yml /srv/methodology/

ENV PATH=/srv/backend/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    INNO_QUESTION_SET_PATH=/srv/methodology/dimensions.yml \
    FILE_STORAGE_DIR=/srv/files \
    PORT=8000

USER app

# Fail the build, not the first request, if the image cannot do its job: the question
# set loads with all 12 dimensions, every AI touchpoint has its settings and prompt, and
# the PDF libraries and fonts are found. It runs as the user the container runs as, so a
# file that user cannot read fails here too. ENVIRONMENT=test only so that no secret is
# asked for here; the running container sets its own.
RUN ENVIRONMENT=test python -m app.selfcheck
EXPOSE 8000

# The API answers on /api/v1/health without signing in. A worker or a one-off command
# started from this image overrides this check (see docs/architecture/docker.md).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/api/v1/health', timeout=4)"

# The API. The host puts its own proxy in front and says which proxy to trust with
# FORWARDED_ALLOW_IPS (uvicorn reads it), so that the sign-in limit sees each visitor's
# own address and not the proxy's.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\""]
