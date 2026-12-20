"""Die Selbsthosting-Doku passt zum Repo (docs/selfhosting).

Damit sie nicht still veraltet:
- jede Variable in Backticks steht in .env.example, in einer Compose-Datei, in
  den Einstellungen von scripts/deploy.sh oder ist ein Fehlercode der App,
- jeder Dienst in einem ``docker compose …``-Befehl steht in einer Compose-Datei,
- jeder Pfad ins Repo und jeder relative Link zeigt auf eine vorhandene Datei.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs" / "selfhosting"
PAGES = sorted(DOCS.rglob("*.md"))
EXAMPLES = sorted(p for p in (DOCS / "beispiele").iterdir() if p.suffix != ".md")
COMPOSE_FILES = sorted(REPO.glob("docker-compose*.yml"))

REPO_DIRS = ("app/", "deploy/", "docs/", "renderer/", "scripts/", ".github/")
VAR = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
CODE_SPAN = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
LINK = re.compile(r"\]\(([^)\s]+)\)")
FENCE = re.compile(r"^```[^\n]*\n(.*?)^```", re.S | re.M)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _prose(text: str) -> str:
    """Text ohne Codeblöcke."""
    return FENCE.sub("", text)


def _known_variables() -> set[str]:
    names = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", _read(REPO / ".env.example"), re.M))
    for f in COMPOSE_FILES:
        names |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)", _read(f)))
        names |= set(re.findall(r"^\s+([A-Z][A-Z0-9_]+):", _read(f), re.M))
    # Einstellungen, die /etc/htmlshare-updater/<instanz>.conf überschreiben darf.
    names |= set(re.findall(r"^([A-Z][A-Z0-9_]+)=", _read(REPO / "scripts" / "deploy.sh"), re.M))
    return names


def _error_codes() -> set[str]:
    codes: set[str] = set()
    # App und die mitgelieferten Dienste (ytfetch, transcoder) melden Fehlercodes.
    files = [f for d in ("app", "ytfetch", "transcoder") for f in (REPO / d).rglob("*.py")]
    for f in files:
        if "tests" not in f.parts:
            codes |= set(re.findall(r"\"([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\"", _read(f)))
    return codes


def _services() -> set[str]:
    names: set[str] = set()
    for f in COMPOSE_FILES:
        block = re.search(r"^services:\n(.*?)(?=^\S|\Z)", _read(f), re.S | re.M)
        if block:
            names |= set(re.findall(r"^  ([a-z][a-z0-9-]*):", block.group(1), re.M))
    return names


def test_pages_exist():
    names = {p.name for p in DOCS.glob("*.md")}
    for n in range(8):
        assert any(name.startswith(f"0{n}-") for name in names), f"0{n}-… fehlt"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(DOCS)))
def test_variables_are_known(page):
    known = _known_variables() | _error_codes()
    unknown = {
        span for span in CODE_SPAN.findall(_prose(_read(page)))
        if VAR.match(span) and span not in known
    }
    assert not unknown, f"unbekannte Variablen: {sorted(unknown)}"


def _compose_services_in(code: str) -> list[str]:
    found: list[str] = []
    with_args = {"--tail", "--entrypoint", "--format", "-u", "--user", "-w", "--workdir", "-e", "--env"}
    for line in code.replace("\\\n", " ").splitlines():
        line = re.sub(r"\s#.*$", "", line)  # Kommentar hinter dem Befehl
        for cmd in re.findall(r"docker compose ((?:[^|;&<>]|&(?!&))+)", line):
            tokens = cmd.split()
            sub, rest = tokens[0], tokens[1:]
            if sub not in {"logs", "exec", "run", "ps", "up", "stop", "start", "restart", "build", "pull", "cp", "port"}:
                continue
            args, skip = [], False
            for tok in rest:
                if skip:
                    skip = False
                    continue
                if tok in with_args:
                    skip = True
                    continue
                if tok.startswith("-"):
                    continue
                args.append(tok)
            if sub == "cp":
                found += [a.split(":", 1)[0] for a in args if ":" in a]
            elif sub in {"exec", "run"}:
                found += args[:1]
            else:
                found += args
    return found


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(DOCS)))
def test_compose_services_exist(page):
    services = _services()
    code = "\n".join(FENCE.findall(_read(page)))
    code += "\n" + "\n".join(CODE_SPAN.findall(_prose(_read(page))))
    unknown = {s for s in _compose_services_in(code) if s not in services}
    assert not unknown, f"unbekannte Dienste: {sorted(unknown)}"


def _resolve(page: Path, ref: str) -> Path | None:
    ref = ref.split("#", 1)[0]
    if not ref:
        return None
    for base in (page.parent, REPO):
        candidate = (base / ref).resolve()
        if candidate.exists():
            return candidate
    return page.parent / ref


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(DOCS)))
def test_links_point_to_files(page):
    missing = []
    for ref in LINK.findall(_read(page)):
        if re.match(r"^[a-z]+:", ref) or ref.startswith("#"):
            continue
        target = _resolve(page, ref)
        if target is not None and not target.exists():
            missing.append(ref)
    assert not missing, f"Links ins Leere: {missing}"


def _repo_paths(text: str) -> set[str]:
    out = set()
    for span in CODE_SPAN.findall(_prose(text)):
        span = span.strip()
        if " " in span or "<" in span or "*" in span:
            continue
        if span.startswith(REPO_DIRS):
            out.add(span)
        elif re.fullmatch(r"docker-compose[\w.-]*\.yml", span) and ".override." not in span:
            out.add(span)
        elif span in {".env.example", "CHANGELOG.md"}:
            out.add(span)
    for path in re.findall(r"(?:^|\s)((?:scripts|deploy)/[\w./-]+\.(?:sh|yml|json))", text):
        out.add(path)
    return out


@pytest.mark.parametrize("page", PAGES + EXAMPLES, ids=lambda p: str(p.relative_to(DOCS)))
def test_repo_paths_exist(page):
    missing = sorted(p for p in _repo_paths(_read(page)) if not (REPO / p.rstrip("/")).exists())
    assert not missing, f"Pfade fehlen im Repo: {missing}"


def test_checks_are_not_empty():
    """Die Prüfungen greifen überhaupt (sonst wäre alles grün)."""
    text = "\n".join(_read(p) for p in PAGES)
    assert {"APP_PORT", "TRUSTED_PROXIES", "TLS_CERT_DIR"} <= set(CODE_SPAN.findall(text))
    code = "\n".join(FENCE.findall(text))
    assert {"app", "db", "caddy"} <= set(_compose_services_in(code))
    assert {"scripts/deploy.sh", "docker-compose.caddy.yml"} <= _repo_paths(text)
    assert _compose_services_in("docker compose exec -T app tar czf - .") == ["app"]
    assert _compose_services_in("docker compose logs --tail 80 app") == ["app"]
    assert _compose_services_in("docker compose cp caddy:/data/x ./y") == ["caddy"]
    assert _compose_services_in("docker compose ps   # laufen alle?") == []
