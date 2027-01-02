# TrackForge in a container: the pages, the queue and the core with its own FFmpeg and MKVToolNix.
# Built by .github/workflows/build.yml for amd64 and arm64, published as ghcr.io/maseklab/trackforge.

# Libraries of the pages (Vue, SortableJS, fonts, Tailwind CSS made from the pages). The result is the same for every platform,
# so it is made once on the building machine.
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS web-builder
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY tailwind.config.js ./
COPY scripts/build_web.js ./scripts/
COPY web/ ./web/
RUN npm run --silent build

FROM python:3.12-slim-bookworm

LABEL org.opencontainers.image.title="TrackForge"
LABEL org.opencontainers.image.description="Adds a dub from another copy of a film, checks finished films and repairs them"
LABEL org.opencontainers.image.source="https://github.com/maseklab/trackforge"
LABEL org.opencontainers.image.licenses="MIT"
LABEL org.opencontainers.image.version="0.36.0-dev.10"
LABEL com.centurylinklabs.watchtower.enable="false"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    TZ=UTC \
    TRACKFORGE_DATA=/data \
    TRACKFORGE_MEDIA=/media \
    TRACKFORGE_TOOLS_DIR=/opt/trackforge/tools \
    TRACKFORGE_CONTAINER=1

WORKDIR /app

# Fixes of Debian packages. The layer is made again only when this date changes (scripts/release.py), so an update of the image
# does not download it every time.
ARG DEBIAN_REFRESH=2026-12-31
RUN echo "Debian packages as of ${DEBIAN_REFRESH}" && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates tini tzdata util-linux \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-web.txt ./
# pip is needed only here; nothing in the running container uses it
RUN pip install --no-cache-dir -r requirements-web.txt && python -m pip uninstall -y setuptools wheel pip

# The tool set of this version, checked by SHA-256 and started for a trial. Only the files that decide which set it is, so the
# layer (about 130 MB) stays the same until the set changes.
COPY trackforge_core/toolset.py trackforge_core/toolset.json trackforge_core/context.py /opt/setup/trackforge_core/
RUN touch /opt/setup/trackforge_core/__init__.py && cd /opt/setup \
    && python -c "from trackforge_core import toolset as t; s = t.install(t.default_root()); print(s.set, s.versions); assert s.state == 'ready'" \
    && rm -rf /opt/setup

COPY VERSION LICENSE THIRD-PARTY-NOTICES.md CHANGELOG.md ./
COPY trackforge_core/ ./trackforge_core/
COPY trackforge_web/ ./trackforge_web/
COPY web/ ./web/
COPY --from=web-builder /src/web/vendor/ ./web/vendor/
COPY docker/entrypoint.sh /usr/local/bin/trackforge-start
RUN chmod 755 /usr/local/bin/trackforge-start && mkdir -p /data /media /sources && TRACKFORGE_DATA=/tmp/selftest python -m trackforge_web --selftest \
    && rm -rf /tmp/selftest

EXPOSE 8484/tcp
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=60s --timeout=10s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request as u; u.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('TRACKFORGE_PORT', '8484'), timeout=8)"]

# tini takes over processes whose parent ended (a stopped repair leaves no zombies) and passes the stop of the container on
ENTRYPOINT ["tini", "--", "trackforge-start"]
