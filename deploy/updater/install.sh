#!/bin/sh
# Richtet den Update-Dienst für eine Instanz ein (als root, idempotent).
#
#   sudo sh deploy/updater/install.sh <instanz> <stack-verzeichnis> \
#       [--deploy-key <datei>] [--channel stable|rc] [--auto] \
#       [--admin-mail <adresse> --mail-from <adresse> --smtp smtp://host:25]
#
# Legt an bzw. aktualisiert:
#   - Benutzer htmlupd (System, Gruppe docker), Home /var/lib/htmlshare-updater
#   - /etc/htmlshare-updater/<instanz>.conf (nur neu)
#   - /var/lib/htmlshare-updater/<instanz>/{queue,requests,logs}, /var/backups/htmlshare/<instanz>
#   - /usr/local/bin/htmlshare-updater, /usr/local/lib/htmlshare-updater/*
#   - systemd-Units (Path, Refresh-Timer, ytfetch-Timer; Auto-Timer nur mit --auto)
#   - Besitz des Checkouts → htmlupd; Deploy-Key → ~htmlupd/.ssh
#   - .env: HTMLSHARE_INSTANCE, UPDATE_QUEUE_HOST_DIR
# Danach muss die App einmal neu starten (Bind-Mount): sudo -u htmlupd sh scripts/deploy.sh --rebuild
set -eu

[ "$(id -u)" = 0 ] || { echo "Bitte als root (sudo) ausführen." >&2; exit 2; }

INSTANCE=${1:-}; STACK_DIR=${2:-}
[ -n "$INSTANCE" ] && [ -n "$STACK_DIR" ] || { sed -n '2,20p' "$0" >&2; exit 2; }
case "$INSTANCE" in *[!a-z0-9_-]*) echo "Instanzname nur a-z, 0-9, _ und -" >&2; exit 2 ;; esac
shift 2
DEPLOY_KEY=""; CHANNEL=stable; AUTO=0; ADMIN_MAIL=""; MAIL_FROM=""; SMTP_URL=""
while [ $# -gt 0 ]; do
    case "$1" in
        # Früher Pflicht (Signaturprüfung); wird für alte Aufrufe noch
        # angenommen und ignoriert.
        --signers) shift 2 ;;
        --deploy-key) DEPLOY_KEY=$2; shift 2 ;;
        --channel) CHANNEL=$2; shift 2 ;;
        --auto) AUTO=1; shift ;;
        --admin-mail) ADMIN_MAIL=$2; shift 2 ;;
        --mail-from) MAIL_FROM=$2; shift 2 ;;
        --smtp) SMTP_URL=$2; shift 2 ;;
        *) echo "Unbekannte Option $1" >&2; exit 2 ;;
    esac
done
STACK_DIR=$(cd "$STACK_DIR" && pwd)
[ -d "$STACK_DIR/.git" ] && [ -f "$STACK_DIR/.env" ] || { echo "$STACK_DIR ist kein Stack mit .env" >&2; exit 2; }
SRC=$(cd "$(dirname "$0")" && pwd)
HOME_DIR=/var/lib/htmlshare-updater
STATE_DIR=$HOME_DIR/$INSTANCE
QUEUE_DIR=$STATE_DIR/queue
BACKUP_DIR=/var/backups/htmlshare/$INSTANCE
ETC=/etc/htmlshare-updater

say() { echo "[install] $*"; }

for bin in git jq curl flock docker ssh-keygen; do
    command -v "$bin" >/dev/null 2>&1 && continue
    case "$bin" in
        jq) say "installiere jq"; apt-get install -y -q jq >/dev/null ;;
        *) echo "$bin fehlt" >&2; exit 2 ;;
    esac
done

if ! id htmlupd >/dev/null 2>&1; then
    say "lege Benutzer htmlupd an"
    useradd --system --home-dir "$HOME_DIR" --create-home --shell /usr/sbin/nologin htmlupd
fi
usermod -aG docker htmlupd

install -d -m 0755 "$ETC"

CONF=$ETC/$INSTANCE.conf
if [ ! -f "$CONF" ]; then
    say "lege $CONF an"
    cat > "$CONF" <<EOF
# HTMLShare-Instanz $INSTANCE — gelesen von scripts/deploy.sh und htmlshare-updater.
# Nur root darf diese Datei ändern; die App sieht sie nicht.
STACK_DIR="$STACK_DIR"
CHANNEL="$CHANNEL"
# Sperre: nur diese Version (oder keine neue) — z. B. PINNED="v0.5.3"
PINNED=""
AUTO_UPDATE="$AUTO"
BACKUP_DIR="$BACKUP_DIR"
KEEP_BACKUPS=10
PULL_IMAGES=0
# Fertige Images bei PULL_IMAGES=1 (eigene Registry oder ein Fork)
IMAGE_BASE="ghcr.io/htmlshare-de/htmlshare"
HEALTH_TIMEOUT=180
# Mail des Hosts, wenn ein Update scheitert (die App ist dann evtl. nicht da)
ADMIN_MAIL="$ADMIN_MAIL"
MAIL_FROM="$MAIL_FROM"
SMTP_URL="$SMTP_URL"
EOF
    chmod 0644 "$CONF"
else
    say "$CONF besteht, bleibt unverändert"
fi

APP_GID=$(cd "$STACK_DIR" && docker compose exec -T app id -g 2>/dev/null || echo 999)
install -d -m 0750 -o htmlupd -g htmlupd "$STATE_DIR" "$STATE_DIR/requests" "$STATE_DIR/logs"
# Die App (Container-Benutzer, GID $APP_GID) schreibt hier request.json.
install -d -m 2775 -o htmlupd -g "$APP_GID" "$QUEUE_DIR"
chmod 0755 "$HOME_DIR" "$STATE_DIR"
install -d -m 0700 -o htmlupd -g htmlupd "$BACKUP_DIR"

install -d -m 0755 /usr/local/lib/htmlshare-updater
install -m 0644 "$STACK_DIR/scripts/lib-versions.sh" "$STACK_DIR/scripts/changelog-section.sh" /usr/local/lib/htmlshare-updater/
install -m 0755 "$SRC/htmlshare-updater" /usr/local/bin/htmlshare-updater

if [ -n "$DEPLOY_KEY" ]; then
    install -d -m 0700 -o htmlupd -g htmlupd "$HOME_DIR/.ssh"
    install -m 0600 -o htmlupd -g htmlupd "$DEPLOY_KEY" "$HOME_DIR/.ssh/htmlshare_deploy"
    printf 'Host github.com\n  IdentityFile ~/.ssh/htmlshare_deploy\n  IdentitiesOnly yes\n' > "$HOME_DIR/.ssh/config"
    chown htmlupd:htmlupd "$HOME_DIR/.ssh/config"
    chmod 0600 "$HOME_DIR/.ssh/config"
    if ! grep -q '^github.com ' "$HOME_DIR/.ssh/known_hosts" 2>/dev/null; then
        ssh-keyscan -t ed25519 github.com 2>/dev/null >> "$HOME_DIR/.ssh/known_hosts"
        chown htmlupd:htmlupd "$HOME_DIR/.ssh/known_hosts"
    fi
fi

say "Checkout gehört jetzt htmlupd"
chown -R htmlupd:htmlupd "$STACK_DIR"

env_set() {
    if grep -q "^$1=" "$STACK_DIR/.env"; then
        sed -i "s#^$1=.*#$1=$2#" "$STACK_DIR/.env"
    else
        printf '%s=%s\n' "$1" "$2" >> "$STACK_DIR/.env"
    fi
}
env_set HTMLSHARE_INSTANCE "$INSTANCE"
env_set UPDATE_QUEUE_HOST_DIR "$QUEUE_DIR"

for u in "$SRC"/systemd/*; do
    install -m 0644 "$u" /etc/systemd/system/
done
for unit in htmlshare-updater@ htmlshare-updater-refresh@ htmlshare-updater-auto@ htmlshare-updater-ytfetch@; do
    d=/etc/systemd/system/$unit$INSTANCE.service.d
    install -d -m 0755 "$d"
    printf '[Service]\nReadWritePaths=%s\n' "$STACK_DIR" > "$d/stack.conf"
done
systemctl daemon-reload
systemctl enable --now "htmlshare-updater@$INSTANCE.path" "htmlshare-updater-refresh@$INSTANCE.timer" >/dev/null
# Läuft immer; ohne Profil youtube-offline tut er nichts.
systemctl enable --now "htmlshare-updater-ytfetch@$INSTANCE.timer" >/dev/null
if [ "$(. "$CONF"; echo "${AUTO_UPDATE:-0}")" = 1 ]; then
    systemctl enable --now "htmlshare-updater-auto@$INSTANCE.timer" >/dev/null
else
    systemctl disable --now "htmlshare-updater-auto@$INSTANCE.timer" >/dev/null 2>&1 || true
fi
systemctl start "htmlshare-updater-refresh@$INSTANCE.service" || true

say "fertig. Noch nötig: App mit Bind-Mount neu starten:"
say "  cd $STACK_DIR && sudo -u htmlupd sh scripts/deploy.sh --rebuild"
say "Danach in der App: Admin → System „Updates aus dem Admin-Bereich“ einschalten."
say "Updates starten Superadmins (ernennen: docker compose exec app python -m app.cli grant-superadmin <email>)."
