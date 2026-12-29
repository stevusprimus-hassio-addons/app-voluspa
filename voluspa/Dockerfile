ARG BUILD_FROM=python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254
FROM node:24-bookworm-slim AS frontend
WORKDIR /ui
COPY ui/package*.json ./
RUN npm ci --omit=dev --no-audit --no-fund
COPY ui/ .
RUN npm run build

FROM ${BUILD_FROM}
ARG BUILD_VERSION=0.3.3
ARG BUILD_ARCH
LABEL io.hass.type="app" io.hass.version="${BUILD_VERSION}" io.hass.arch="${BUILD_ARCH}" org.opencontainers.image.source="https://github.com/stevusprimus-hassio-addons/app-voluspa"
WORKDIR /opt
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 ca-certificates && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir -r requirements.txt
COPY __init__.py weights.py ./voluspa/
RUN python -m voluspa.weights
COPY *.py ./voluspa/
COPY --from=frontend /ui/dist ./voluspa/ui/dist
CMD ["python", "-m", "uvicorn", "voluspa.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8787", "--no-access-log", "--no-proxy-headers"]
