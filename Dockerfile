# syntax=docker/dockerfile:1

# ---- build stage: install the package and its extras into a virtualenv ----
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
COPY pyproject.toml README.md ./
COPY src ./src

RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install ".[dashboard]"

# ---- runtime stage: slim image, non-root user, no build tooling ----
FROM python:3.12-slim AS runtime

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    REPORTING_DB=/data/warehouse/warehouse.db \
    REPORTING_REPORT=/data/warehouse/report.xlsx

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
    && mkdir -p /app /data/incoming /data/warehouse \
    && chown -R app:app /app /data

COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY --chown=app:app monitor.py ./

USER app
EXPOSE 5006

ENTRYPOINT ["reporting-engine"]
CMD ["--help"]
