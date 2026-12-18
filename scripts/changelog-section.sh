#!/bin/sh
# Gibt einen Abschnitt aus CHANGELOG.md aus (ohne die Überschrift).
#
#   sh scripts/changelog-section.sh 0.6.1 [CHANGELOG.md]       # ## [0.6.1] — …
#   sh scripts/changelog-section.sh Unreleased [CHANGELOG.md]  # ## [Unreleased]
#
# Exit 1, wenn es den Abschnitt nicht gibt oder er leer ist. Genutzt von
# .github/workflows/release.yml und deploy/updater/htmlshare-updater.
set -eu
want="$1"
file="${2:-CHANGELOG.md}"
awk -v want="$want" '
    /^## \[/ {
        if (inside) exit
        head = $0
        sub(/^## \[/, "", head); sub(/\].*$/, "", head)
        if (head == want) { inside = 1; next }
    }
    /^\[[^]]+\]: / { if (inside) exit }
    inside { print; if ($0 ~ /[^[:space:]]/) found = 1 }
    END { exit found ? 0 : 1 }
' "$file"
