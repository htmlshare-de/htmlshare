"""``docs/hilfe/hilfe-index.json`` aus dem Frontmatter der Hilfeseiten erzeugen.

Aufruf im Repo-Wurzelverzeichnis (oder im App-Container unter ``/app``):

    python scripts/doku-index.py           # schreibt die Datei
    python scripts/doku-index.py --check   # Exit 1, wenn sie nicht aktuell ist

Die Datei ordnet je Bereich jeder App-Route eine Hilfeseite zu („Hilfe zu
dieser Seite“). Maßgeblich ist ``routen`` im Frontmatter; die erste Route
einer Seite ist ihre Hauptroute.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import help as help_svc  # noqa: E402


def main() -> int:
    target = help_svc.HELP_DIR / "hilfe-index.json"
    text = json.dumps(help_svc.build_index(), ensure_ascii=False, indent=2) + "\n"
    if "--check" in sys.argv:
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        if current.replace("\r\n", "\n") != text:
            print("hilfe-index.json ist nicht aktuell: python scripts/doku-index.py")
            return 1
        return 0
    target.write_text(text, encoding="utf-8", newline="\n")
    print(f"{target}: {sum(len(v) for v in json.loads(text).values())} Routen")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
