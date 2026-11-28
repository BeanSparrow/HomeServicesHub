FROM python:3.13-slim

ARG TARGETARCH
ARG SPEEDTEST_VERSION=1.2.0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HSH_DATA_DIR=/data \
    OUI_FILE=/app/oui.csv

# arp-scan (prod LAN scan), fping (dev LAN scan), curl for build-time downloads.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata arp-scan fping curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Ookla speedtest CLI. Runtime use still requires SPEEDTEST_ACCEPT_LICENSE=true.
RUN case "${TARGETARCH:-amd64}" in \
      amd64) ARCH=x86_64 ;; arm64) ARCH=aarch64 ;; *) ARCH=x86_64 ;; \
    esac \
    && curl -fsSL "https://install.speedtest.net/app/cli/ookla-speedtest-${SPEEDTEST_VERSION}-linux-${ARCH}.tgz" \
       | tar -xz -C /usr/local/bin speedtest \
    || echo "WARNING: speedtest CLI download failed; speed tests will report an error"

WORKDIR /app

# IEEE OUI registry for vendor lookup (optional: lookups return nothing if this fails).
RUN curl -fsSL -A "Mozilla/5.0" -o /app/oui.csv https://standards-oui.ieee.org/oui/oui.csv \
    || echo "WARNING: OUI download failed; vendor lookup disabled"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY collector ./collector
COPY migrations ./migrations
COPY web ./web
COPY wsgi.py .

# Default: collector. The web service overrides the command with gunicorn (see compose.yaml).
CMD ["python", "-m", "collector"]
