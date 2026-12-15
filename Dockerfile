# Stage 1: Build Svelte 5 + Tailwind CSS v4 frontend bundle
FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend-builder

WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Minimal Python runtime with OpenSSH client for ssh_linux / ssh_windows move backends
FROM python:3.12-slim

LABEL org.opencontainers.image.source="https://github.com/merrystar/movarr" \
      org.opencontainers.image.description="Automated media classifier, mover, and media-stack integrator" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/config \
    PATH="/opt/venv/bin:$PATH" \
    INBOX_DIR=/data/inbox \
    MEDIA_DIR=/data/media \
    DB_FILE=/config/movarr.db \
    SETTINGS_FILE=/config/settings.json \
    WEB_UI_HOST=0.0.0.0 \
    WEB_UI_PORT=8787 \
    UMASK=002

RUN apt-get update \
    && apt-get install -y --no-install-recommends openssh-client gosu \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/venv \
    && mkdir -p /app /config /data/inbox /data/media

WORKDIR /app

COPY requirements.txt ./
RUN /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

COPY movarr.py ./
COPY movarr/ ./movarr/
COPY --from=frontend-builder /src/movarr/static ./movarr/static
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

EXPOSE 8787

VOLUME ["/config", "/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/api/auth/status', timeout=3)" || exit 1

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["/opt/venv/bin/python", "movarr.py"]
