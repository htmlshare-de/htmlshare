# Gemeinsame Funktionen für Versionen und Tags (POSIX sh).
# Eingebunden von scripts/deploy.sh und deploy/updater/htmlshare-updater.

TAG_RE='^v[0-9]+\.[0-9]+\.[0-9]+(-rc[0-9]+)?$'

# is_tag v0.6.1 → 0, sonst 1
is_tag() {
    printf '%s\n' "$1" | grep -Eq "$TAG_RE"
}

# is_rc v0.6.1-rc2 → 0
is_rc() {
    case "$1" in *-rc*) return 0 ;; *) return 1 ;; esac
}

# vkey v0.6.1-rc2 → sortierbarer Schlüssel (Text), Vorabversion vor Version:
#   0.6.0-rc1 < 0.6.0-rc2 < 0.6.0 < 0.6.1
vkey() {
    printf '%s\n' "${1#v}" | awk -F'[.-]' '{
        fin = 1; rc = 0
        if ($4 != "") { fin = 0; rc = substr($4, 3) + 0 }
        printf "%06d%06d%06d%d%06d\n", $1, $2, $3, fin, rc
    }'
}

# vgt A B → 0, wenn A neuer ist als B
vgt() {
    awk -v a="$(vkey "$1")" -v b="$(vkey "$2")" 'BEGIN { exit !((a "") > (b "")) }'
}

# vge A B → 0, wenn A gleich oder neuer ist als B
vge() {
    [ "$(vkey "$1")" = "$(vkey "$2")" ] || vgt "$1" "$2"
}

# highest_tag: liest Tags von stdin, gibt den neuesten gültigen aus
highest_tag() {
    while IFS= read -r t; do
        is_tag "$t" && printf '%s %s\n' "$(vkey "$t")" "$t"
    done | sort | tail -n 1 | cut -d' ' -f2
}

# current_tag: neuester gültiger Tag genau auf HEAD (leer, wenn keiner)
current_tag() {
    git tag --points-at HEAD 2>/dev/null | highest_tag
}

# min_from_of TAG → Mindeststand aus deploy/upgrade.json im Tag (leer = keiner)
min_from_of() {
    git show "$1:deploy/upgrade.json" 2>/dev/null \
        | tr -d '\n' \
        | sed -n 's/.*"min_from"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p'
}
