#!/bin/sh
# Rollout einer HTMLShare-Instanz auf eine bestimmte Version (Git-Tag).
# Läuft auf jedem Docker-Host gleich, im Stack-Verzeichnis:
#
#   sh scripts/deploy.sh v0.6.1          # genau diese Version ausrollen
#   sh scripts/deploy.sh v0.6.1 --rebuild  # dieselbe Version neu bauen
#   sh scripts/deploy.sh --rebuild       # aktuellen Stand neu bauen (.env geändert)
#   sh scripts/deploy.sh                 # ALT: git pull auf dem Zweig (Übergang)
#   sh scripts/deploy.sh v0.39.0 --umzug # einmalig: Wechsel auf ein Repo mit
#                                        # eigener Historie (origin vorher umstellen)
#
# Prüft vor dem ersten Schreiben: Tag vorhanden, auf main (eine Signatur wird seit 0.14.0 nicht mehr
# verlangt; wer Tags anlegen darf, regelt der Tag-Schutz auf GitHub),
# neuer als der laufende Stand (kein Downgrade), Kanal, Sperre (PINNED),
# Zwischenstopp (deploy/upgrade.json: min_from). Dann Sicherung der Datenbank
# auf den Host, Checkout des Tags, Bauen bzw. Holen der Images, Start,
# Healthcheck mit Versionsvergleich. Scheitert der Start und hat sich die
# Datenbank-Revision nicht geändert, läuft automatisch wieder der alte Stand.
#
# --umzug gilt nur, wenn laufender Stand und Ziel keinen gemeinsamen Commit
# haben (neues Repo mit frischer Historie). Statt der Vorfahren-Prüfung zählt
# dann nur die Nummer: Das Ziel muss neuer sein als der laufende Stand (Tag auf
# HEAD, sonst die Version aus /healthz). Kanal, Sperre und Zwischenstopp gelten
# wie sonst. Der alte Commit bleibt als Zweig `umzug-alt` erreichbar.
#
# Einstellungen je Instanz (optional, root-eigen):
#   /etc/htmlshare-updater/<instanz>.conf  (CHANNEL, PINNED, BACKUP_DIR, …)
# Instanzname: HTMLSHARE_INSTANCE aus .env, sonst COMPOSE_PROJECT_NAME.
#
# Exit 0 = erfolgreich, 2 = abgelehnt (nichts geändert), 3 = gescheitert und
# zurückgerollt, 1 = gescheitert (Rücknahme von Hand, Sicherung siehe Ausgabe).
# Die letzte Zeile beginnt immer mit „[deploy] RESULT“ (für den Update-Dienst).
set -eu

cd "$(dirname "$0")/.."
STACK_DIR=$(pwd)
. "$STACK_DIR/scripts/lib-versions.sh"

TARGET=""
REBUILD=0
UNPIN=0
UMZUG=0
for arg in "$@"; do
    case "$arg" in
        --rebuild|--no-pull) REBUILD=1 ;;
        --unpin) UNPIN=1 ;;
        --umzug) UMZUG=1 ;;
        v*) TARGET="$arg" ;;
        *) echo "Aufruf: sh scripts/deploy.sh [vX.Y.Z[-rcN]] [--rebuild] [--unpin] [--umzug]" >&2; exit 2 ;;
    esac
done

FROM=""
TO="$TARGET"
BACKUP="(keins)"

result() {
    # result <state> <exit> <meldung>
    echo "[deploy] RESULT state=$1 from=${FROM:-none} to=${TO:-none} backup=$BACKUP message=$3"
    exit "$2"
}
reject() { echo "[deploy] Abgelehnt: $*" >&2; result rejected 2 "$*"; }
log() { echo "[deploy] $*"; }

if [ ! -f .env ]; then
    echo "[deploy] Keine .env im $STACK_DIR — falsches Verzeichnis?" >&2
    result rejected 2 "keine .env"
fi
env_get() { grep -E "^$1=" .env | tail -n1 | cut -d= -f2- ; }
APP_PORT=$(env_get APP_PORT); APP_PORT=${APP_PORT:-8000}
INSTANCE=$(env_get HTMLSHARE_INSTANCE)
[ -n "$INSTANCE" ] || INSTANCE=$(env_get COMPOSE_PROJECT_NAME)
[ -n "$INSTANCE" ] || INSTANCE=$(basename "$STACK_DIR")

CONF=${HTMLSHARE_UPDATER_CONF:-/etc/htmlshare-updater/$INSTANCE.conf}
CHANNEL=stable
PINNED=""
BACKUP_DIR=/var/backups/htmlshare/$INSTANCE
KEEP_BACKUPS=10
PULL_IMAGES=0
# Fertige Images (mit PULL_IMAGES=1): <IMAGE_BASE>:<tag>, <IMAGE_BASE>-renderer:<tag>
# und <IMAGE_BASE>-transcoder:<tag>; mit Profil youtube-offline dazu
# <IMAGE_BASE>-ytfetch:api1 (rollend, docs/adr/0014).
IMAGE_BASE=ghcr.io/htmlshare-de/htmlshare
HEALTH_TIMEOUT=180
# shellcheck disable=SC1090
[ -r "$CONF" ] && . "$CONF"

TS=$(date +%Y%m%d-%H%M%S)
FROM=$(current_tag)
PREV_COMMIT=$(git rev-parse HEAD)

running_version() {
    curl -fsS "http://127.0.0.1:$APP_PORT/healthz" 2>/dev/null \
        | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p'
}

if [ "$UMZUG" = 1 ]; then
    [ -n "$TARGET" ] || reject "--umzug braucht eine Zielversion"
    if [ -z "$FROM" ]; then
        v=$(running_version || true)
        is_tag "v$v" && FROM="v$v"
    fi
    [ -n "$FROM" ] || reject "--umzug: laufende Version unbekannt (kein Tag auf HEAD, /healthz ohne Version)"
fi

# --- Ziel bestimmen und prüfen ------------------------------------------------

if [ -n "$TARGET" ]; then
    is_tag "$TARGET" || reject "$TARGET hat nicht die Form vX.Y.Z oder vX.Y.Z-rcN"
    log "Hole Tags von origin"
    git fetch --quiet --tags --force --prune --prune-tags origin
    git rev-parse -q --verify "refs/tags/$TARGET" >/dev/null || reject "Tag $TARGET gibt es nicht"
    TARGET_COMMIT=$(git rev-parse "$TARGET^{commit}")
    git merge-base --is-ancestor "$TARGET_COMMIT" origin/main || reject "$TARGET liegt nicht auf main"

    if [ "$UMZUG" = 1 ]; then
        # Nur für getrennte Historien; sonst gilt der normale Weg mit der
        # Vorfahren-Prüfung, und --umzug darf sie nicht aushebeln.
        if git merge-base "$PREV_COMMIT" "$TARGET_COMMIT" >/dev/null 2>&1; then
            reject "--umzug nur beim Wechsel auf ein Repo mit eigener Historie; $TARGET hängt mit dem laufenden Stand zusammen (ohne --umzug ausrollen)"
        fi
        vgt "$TARGET" "$FROM" || reject "$TARGET ist nicht neuer als $FROM (kein Downgrade)"
    elif [ "$TARGET_COMMIT" = "$PREV_COMMIT" ]; then
        [ "$REBUILD" = 1 ] || reject "$TARGET läuft schon (neu bauen mit --rebuild)"
    else
        # Kein Downgrade: Das Ziel muss den laufenden Stand enthalten …
        git merge-base --is-ancestor "$PREV_COMMIT" "$TARGET_COMMIT" \
            || reject "$TARGET ist älter als der laufende Stand oder liegt daneben (kein Downgrade)"
        # … und eine höhere Nummer tragen.
        if [ -n "$FROM" ] && ! vgt "$TARGET" "$FROM"; then
            reject "$TARGET ist nicht neuer als $FROM (kein Downgrade)"
        fi
    fi
    if [ "$CHANNEL" != rc ] && is_rc "$TARGET"; then
        reject "$TARGET ist eine Vorabversion, diese Instanz nimmt nur Versionen (Kanal $CHANNEL)"
    fi
    if [ -n "$PINNED" ] && [ "$UNPIN" != 1 ] && [ "$TARGET" != "$PINNED" ]; then
        reject "Instanz $INSTANCE ist auf $PINNED festgesetzt (aufheben in $CONF)"
    fi
    MIN_FROM=$(min_from_of "$TARGET")
    if [ -n "$MIN_FROM" ]; then
        if [ -z "$FROM" ] || ! vge "$FROM" "v${MIN_FROM#v}"; then
            reject "Zwischenstopp nötig: erst v${MIN_FROM#v}, dann $TARGET"
        fi
    fi
elif [ "$REBUILD" = 1 ]; then
    TO="$FROM"
    log "Baue den laufenden Stand neu (${FROM:-$(git rev-parse --short HEAD)})"
else
    [ -z "$PINNED" ] || reject "Instanz $INSTANCE ist auf $PINNED festgesetzt"
    log "WARNUNG: Aufruf ohne Version zieht den Zweig (Übergang). Künftig: sh scripts/deploy.sh vX.Y.Z"
fi

# --- Sicherung ----------------------------------------------------------------

db_running() { [ -n "$(docker compose ps -q --status running db 2>/dev/null)" ]; }
alembic_rev() {
    docker compose exec -T db sh -c \
        'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select version_num from alembic_version"' \
        2>/dev/null || true
}

REV_BEFORE=""
if db_running; then
    # Ohne Schreibrecht im Sicherungsordner (Aufruf von Hand vor der
    # Einrichtung des Update-Dienstes) landet die Sicherung im eigenen Home.
    if ! { mkdir -p "$BACKUP_DIR" 2>/dev/null && [ -w "$BACKUP_DIR" ]; }; then
        BACKUP_DIR="$HOME/htmlshare-backups/$INSTANCE"
        mkdir -p "$BACKUP_DIR"
    fi
    BACKUP="$BACKUP_DIR/pre-${FROM:-$(git rev-parse --short HEAD)}-to-${TO:-pull}-$TS.sql.gz"
    log "Sicherung → $BACKUP"
    if ! docker compose exec -T db sh -c \
        'set -o pipefail; pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" | gzip' > "$BACKUP.tmp" \
        || ! gzip -t "$BACKUP.tmp" 2>/dev/null; then
        rm -f "$BACKUP.tmp"
        BACKUP="(keins)"
        reject "Sicherung der Datenbank gescheitert, nichts geändert"
    fi
    mv "$BACKUP.tmp" "$BACKUP"
    chmod 600 "$BACKUP"
    # Nur die neuesten KEEP_BACKUPS behalten.
    ls -1t "$BACKUP_DIR"/pre-*.sql.gz 2>/dev/null | tail -n +"$((KEEP_BACKUPS + 1))" | while IFS= read -r old; do
        rm -f "$old"
    done
    REV_BEFORE=$(alembic_rev)
else
    log "Kein laufender db-Container — Erststart, keine Sicherung."
fi

# --- Ausrollen ----------------------------------------------------------------

start_stack() {
    # start_stack <tag oder leer>
    tag="$1"
    APP_TAG=${tag:-local}
    APP_VERSION=${tag#v}
    GIT_COMMIT=$(git rev-parse --short HEAD)
    export APP_TAG APP_VERSION GIT_COMMIT
    if [ "$PULL_IMAGES" = 1 ] && [ -n "$tag" ]; then
        HTMLSHARE_APP_IMAGE=$IMAGE_BASE
        HTMLSHARE_RENDERER_IMAGE=$IMAGE_BASE-renderer
        HTMLSHARE_TRANSCODER_IMAGE=$IMAGE_BASE-transcoder
        HTMLSHARE_YTFETCH_IMAGE=$IMAGE_BASE-ytfetch
        export HTMLSHARE_APP_IMAGE HTMLSHARE_RENDERER_IMAGE HTMLSHARE_TRANSCODER_IMAGE HTMLSHARE_YTFETCH_IMAGE
        services="app renderer transcoder"
        # ytfetch nur, wenn sein Profil an ist: Ein ausdrücklich genannter
        # Dienst würde sonst trotz Profil mitgezogen.
        if docker compose config --services 2>/dev/null | grep -qx ytfetch; then
            services="$services ytfetch"
        fi
        # shellcheck disable=SC2086
        if docker compose pull --quiet $services; then
            docker compose up -d --no-build
            return
        fi
        log "Images unter $IMAGE_BASE nicht erreichbar — baue lokal aus dem Tag"
        unset HTMLSHARE_APP_IMAGE HTMLSHARE_RENDERER_IMAGE HTMLSHARE_TRANSCODER_IMAGE HTMLSHARE_YTFETCH_IMAGE
    fi
    docker compose up -d --build
}

wait_healthy() {
    # wait_healthy <erwartete Version oder leer>
    want="$1"
    i=0
    while [ "$i" -lt "$((HEALTH_TIMEOUT / 2))" ]; do
        body=$(curl -fsS "http://127.0.0.1:$APP_PORT/healthz" 2>/dev/null || true)
        if [ -n "$body" ]; then
            got=$(printf '%s' "$body" | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')
            if [ -z "$want" ] || [ "$got" = "$want" ]; then
                return 0
            fi
        fi
        i=$((i + 1))
        sleep 2
    done
    return 1
}

if [ -n "$TARGET" ]; then
    if [ "$UMZUG" = 1 ]; then
        git branch -f umzug-alt "$PREV_COMMIT"
        log "Umzug: alter Stand bleibt als Zweig umzug-alt ($(git rev-parse --short "$PREV_COMMIT"))"
    fi
    log "Checkout $TARGET (vorher ${FROM:-$(git rev-parse --short HEAD)})"
    git -c advice.detachedHead=false checkout --quiet --detach "$TARGET"
elif [ "$REBUILD" != 1 ]; then
    log "git pull (Stand vorher: $(git rev-parse --short HEAD))"
    git pull --ff-only
    TO=$(current_tag)
fi

log "Bauen und starten (Migrationen laufen im Entrypoint)"
if start_stack "$TO" && wait_healthy "${TO#v}"; then
    log "Alte Images aufräumen"
    docker image prune -f >/dev/null 2>&1 || true
    log "Fertig: ${TO:-$(git rev-parse --short HEAD)} läuft, Sicherung $BACKUP"
    result succeeded 0 "${TO:-$(git rev-parse --short HEAD)} läuft"
fi

# --- Gescheitert ----------------------------------------------------------------

echo "[deploy] App meldet sich nicht mit ${TO:-dem neuen Stand}. Logs: docker compose logs --tail 80 app" >&2
REV_AFTER=$(alembic_rev)
if [ "$REV_AFTER" = "$REV_BEFORE" ] && [ "$(git rev-parse HEAD)" != "$PREV_COMMIT" ]; then
    log "Datenbank unverändert ($REV_BEFORE) — starte wieder ${FROM:-$PREV_COMMIT}"
    git -c advice.detachedHead=false checkout --quiet --detach "$PREV_COMMIT"
    if start_stack "$FROM" && wait_healthy "${FROM#v}"; then
        result rolled_back 3 "Start von ${TO:-neuem Stand} gescheitert, ${FROM:-$PREV_COMMIT} läuft wieder"
    fi
    result failed 1 "Start gescheitert, auch die Rücknahme auf ${FROM:-$PREV_COMMIT} kam nicht hoch"
fi
result failed 1 "Start gescheitert nach Migration ($REV_BEFORE → $REV_AFTER), Rücknahme nur aus der Sicherung"
