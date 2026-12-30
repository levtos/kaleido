FROM node:24-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./frontend/
COPY packages/design-system/ ./packages/design-system/
COPY kaleido/icon.png ./kaleido/
WORKDIR /build/frontend
RUN npm ci
COPY frontend/ ./
RUN npm run check && npm run build

FROM ghcr.io/astral-sh/uv:0.10.12 AS uv
FROM python:3.14.5-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_EDITABLE=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
COPY sdk/ sdk/
COPY src/ src/
RUN uv sync --locked --no-dev

FROM python:3.14.5-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends util-linux ca-certificates git \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 kaleido \
    && useradd --uid 10001 --gid 10001 --no-create-home kaleido
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --from=frontend /build/frontend/dist /app/frontend
COPY migrations/ /app/migrations/
COPY examples/plugin-synthetic /app/examples/plugin-synthetic
COPY examples/plugin-timer-probe /app/examples/plugin-timer-probe
COPY examples/plugin-data-probe /app/examples/plugin-data-probe
COPY examples/plugin-channel-probe /app/examples/plugin-channel-probe
COPY kaleido/rootfs/entrypoint.sh /entrypoint.sh
RUN chmod 0755 /entrypoint.sh
ARG BUILD_VERSION
ARG BUILD_ARCH
ARG SOURCE_REVISION
LABEL io.hass.type="app" io.hass.version="${BUILD_VERSION}" io.hass.arch="${BUILD_ARCH}" \
      org.opencontainers.image.source="https://github.com/levtos/kaleido" \
      org.opencontainers.image.version="${BUILD_VERSION}" \
      org.opencontainers.image.revision="${SOURCE_REVISION}"
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 8099
HEALTHCHECK --interval=30s --start-period=60s --start-interval=2s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8099/health/live', timeout=3)"]
ENTRYPOINT ["/entrypoint.sh"]
