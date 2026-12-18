FROM python:3.12-slim

# curl wird vom Healthcheck genutzt, sonst keine extras.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# keinen Root-Prozess im Container fahren.
RUN groupadd --system app && useradd --system --gid app --create-home app

WORKDIR /app

# Dependencies zuerst, damit Build-Cache greift.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Anwendungs-Code, Migrationen, Scripts
COPY app/ ./app/
COPY alembic.ini docker-entrypoint.sh ./
COPY scripts/ ./scripts/
# Hilfeseiten, Bilder und Videos (services/help.py liest docs/hilfe).
COPY docs/hilfe/ ./docs/hilfe/
RUN chmod +x docker-entrypoint.sh scripts/fetch-vendor.sh

# Vendor-Bundle (Bootstrap, htmx, Alpine, Icons) direkt in den Image-Build
# ziehen — damit `docker compose up` ohne weitere Schritte funktioniert.
RUN bash scripts/fetch-vendor.sh

# PWA-Platzhalter-Icons generieren (kann nach Build durch
# eigene Icons ueberschrieben werden).
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && python app/static/icons/gen.py \
    && mkdir -p /app/uploads \
    # Arbeitsverzeichnisse der Video-Umwandlung (Volumes video-in/-out,
    # docs/adr/0013): müssen im Image dem Benutzer app gehören, sonst legt
    # Docker die Volumes beim ersten Start mit root als Besitzer an.
    && mkdir -p /app/video/in /app/video/out \
    && chown -R app:app /app

# Build-Stand für /healthz und Admin → Wartung (app/version.py).
# Gesetzt von scripts/deploy.sh bzw. .github/workflows/release.yml aus dem
# Git-Tag; ohne Argument „unknown“ bzw. die -dev-Version aus app/version.py.
ARG GIT_COMMIT=unknown
ARG APP_VERSION=
ENV GIT_COMMIT=$GIT_COMMIT     APP_VERSION=$APP_VERSION
LABEL org.opencontainers.image.source="https://github.com/htmlshare-de/htmlshare"       org.opencontainers.image.licenses="AGPL-3.0-or-later"       org.opencontainers.image.revision=$GIT_COMMIT       org.opencontainers.image.version=$APP_VERSION

USER app

EXPOSE 8000

# Entrypoint laeuft Migrationen, dann Uvicorn.
ENTRYPOINT ["./docker-entrypoint.sh"]
