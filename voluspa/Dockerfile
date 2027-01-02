ARG BUILD_FROM=python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254
FROM node:24-bookworm-slim AS frontend
WORKDIR /ui
COPY ui/package*.json ./
RUN npm ci --omit=dev --no-audit --no-fund
COPY ui/ .
RUN npm run build

FROM ${BUILD_FROM}
ARG BUILD_VERSION=0.6.7
ARG BUILD_ARCH
LABEL io.hass.type="app" io.hass.version="${BUILD_VERSION}" io.hass.arch="${BUILD_ARCH}" org.opencontainers.image.source="https://github.com/stevusprimus-hassio-addons/app-voluspa"
WORKDIR /opt
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
# Use current security updates from the pinned Debian release.
# hadolint ignore=DL3008
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 ca-certificates && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir -r requirements.txt
COPY __init__.py weights.py ./voluspa/
RUN python -m voluspa.weights
COPY *.py ./voluspa/
COPY licenses/ ./voluspa/licenses/
COPY --from=frontend /ui/dist ./voluspa/ui/dist
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health', timeout=3).close()"]
CMD ["python", "-m", "uvicorn", "voluspa.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8787", "--no-access-log", "--no-proxy-headers"]
