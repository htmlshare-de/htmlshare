#!/bin/sh
# Startet die App: erst Migrationen (idempotent), dann Uvicorn mit Proxy-Headern.
set -e

echo "[entrypoint] Wende Migrationen an..."
alembic upgrade head

echo "[entrypoint] Starte Uvicorn auf 0.0.0.0:8000..."
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --proxy-headers \
    --forwarded-allow-ips "${TRUSTED_PROXIES:-127.0.0.1}"
