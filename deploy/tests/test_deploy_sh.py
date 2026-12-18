"""Tests für scripts/deploy.sh.

Läuft mit echtem ``git`` gegen ein Wegwerf-Repo mit
Versions-Tags; ``docker``, ``curl`` und ``sleep`` sind Attrappen aus
``fakebin/``. Fixtures in ``conftest.py``. Braucht POSIX-sh — läuft in CI.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from conftest import NEEDS_POSIX

pytestmark = NEEDS_POSIX


def test_newer_tag_is_deployed(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1")
    p = s.deploy("v0.6.1")
    assert p.returncode == 0, p.stdout + p.stderr
    r = s.result(p)
    assert r["state"] == "succeeded" and r["from"] == "v0.6.0" and r["to"] == "v0.6.1"
    assert s.head_tag() == "v0.6.1"
    assert (s.state / "running_version").read_text().strip() == "0.6.1"
    backup = Path(r["backup"])
    assert backup.exists() and backup.parent == s.tmp / "backups"
    assert "v0.6.0-to-v0.6.1" in backup.name


def test_intermediate_versions_may_be_skipped(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1")
    s.release("v0.6.2")
    s.release("v0.6.3")
    p = s.deploy("v0.6.2")
    assert p.returncode == 0 and s.head_tag() == "v0.6.2"


@pytest.mark.parametrize("annotated", [True, False], ids=["annotiert", "einfach"])
def test_tag_needs_no_signature(s, annotated):
    """Seit 0.14.0 genügt ein gewöhnlicher Tag auf main — ohne Signatur."""
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1", annotated=annotated)
    p = s.deploy("v0.6.1")
    assert p.returncode == 0, p.stdout + p.stderr
    assert s.head_tag() == "v0.6.1"


def test_old_conf_with_allowed_signers_still_works(s):
    """Bestehende <instanz>.conf nennen die Schlüsseldatei noch — das stört nicht."""
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1")
    s.write_conf(ALLOWED_SIGNERS=str(s.etc / "fehlt"))
    p = s.deploy("v0.6.1")
    assert p.returncode == 0, p.stdout + p.stderr


def test_downgrade_rejected(s):
    s.release("v0.6.0")
    s.release("v0.6.1")
    s.clone(at="v0.6.1")
    p = s.deploy("v0.6.0")
    assert p.returncode == 2 and "Downgrade" in p.stderr
    assert s.head_tag() == "v0.6.1"


def test_same_version_needs_rebuild(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    p = s.deploy("v0.6.0")
    assert p.returncode == 2 and "--rebuild" in p.stderr
    p = s.deploy("v0.6.0", "--rebuild")
    assert p.returncode == 0, p.stdout + p.stderr


def test_rc_needs_rc_channel(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.7.0-rc1")
    p = s.deploy("v0.7.0-rc1")
    assert p.returncode == 2 and "Vorabversion" in p.stderr
    s.write_conf(CHANNEL="rc")
    p = s.deploy("v0.7.0-rc1")
    assert p.returncode == 0 and (s.state / "running_version").read_text().strip() == "0.7.0-rc1"


def test_pinned_instance_rejected(s):
    s.release("v0.5.3")
    s.clone(at="v0.5.3")
    s.release("v0.6.0")
    s.write_conf(PINNED="v0.5.3")
    p = s.deploy("v0.6.0")
    assert p.returncode == 2 and "festgesetzt" in p.stderr
    p = s.deploy()  # alter Aufruf ohne Version ebenso
    assert p.returncode == 2
    p = s.deploy("v0.6.0", "--unpin")
    assert p.returncode == 0


def test_step_required(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.7.0")
    s.release("v0.8.0", min_from="0.7.0")
    p = s.deploy("v0.8.0")
    assert p.returncode == 2 and "Zwischenstopp nötig: erst v0.7.0" in p.stderr
    assert s.deploy("v0.7.0").returncode == 0
    assert s.deploy("v0.8.0").returncode == 0


def test_tag_off_main_rejected(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1", branch="seitenzweig")
    p = s.deploy("v0.6.1")
    assert p.returncode == 2 and "nicht auf main" in p.stderr


@pytest.mark.parametrize("bad", ["v0.6", "v0.6.1;rm", "vlatest", "v0.6.1-beta"])
def test_bad_tag_names_rejected(s, bad):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    p = s.deploy(bad)
    assert p.returncode == 2 and "Form" in p.stderr


def test_failed_start_without_migration_rolls_back(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1")
    (s.state / "broken").write_text("0.6.1")
    p = s.deploy("v0.6.1")
    assert p.returncode == 3, p.stdout + p.stderr
    assert s.result(p)["state"] == "rolled_back"
    assert s.head_tag() == "v0.6.0"
    assert (s.state / "running_version").read_text().strip() == "0.6.0"


def test_failed_start_after_migration_no_rollback(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1")
    (s.state / "broken").write_text("0.6.1")
    (s.state / "migrate_on").write_text("0.6.1")
    p = s.deploy("v0.6.1")
    assert p.returncode == 1
    r = s.result(p)
    assert r["state"] == "failed" and "Sicherung" in r["message"]
    assert Path(r["backup"]).exists()
    assert s.head_tag() == "v0.6.1"


def test_from_untagged_main_to_first_tag(s):
    """Übergang: Host steht auf einem Commit ohne Tag (ältere Instanzen)."""
    s.release("v0.5.3")
    (s.work / "more.txt").write_text("x")
    s.git("add", "-A")
    s.git("commit", "-q", "-m", "main ohne tag")
    s.git("push", "-q", "origin", "main")
    s.clone()
    s.release("v0.6.0")
    p = s.deploy("v0.6.0")
    assert p.returncode == 0, p.stdout + p.stderr
    assert s.result(p)["from"] == "none"
    # Zurück auf v0.5.3 wäre ein Downgrade gegenüber dem untagged Stand.
    p = s.deploy("v0.5.3")
    assert p.returncode == 2


def test_backups_are_rotated(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.write_conf(KEEP_BACKUPS="2")
    for i in range(1, 5):
        s.release(f"v0.6.{i}")
        assert s.deploy(f"v0.6.{i}").returncode == 0
    assert len(list((s.tmp / "backups").glob("pre-*.sql.gz"))) == 2


# --- Umzug auf ein Repo mit eigener Historie (--umzug) -------------------------


def _new_origin(s, *tags, min_from=None):
    """Zweites Origin mit frischer Historie (kein gemeinsamer Commit)."""
    import shutil

    from conftest import REPO, run

    origin = s.tmp / "neu.git"
    work = s.tmp / "neu-work"
    run("git", "init", "-q", "--bare", "-b", "main", str(origin), cwd=s.tmp)
    run("git", "init", "-q", "-b", "main", str(work), cwd=s.tmp)
    run("git", "config", "user.email", "release@example.org", cwd=work)
    run("git", "config", "user.name", "Release", cwd=work)
    (work / "scripts").mkdir()
    for name in ("deploy.sh", "lib-versions.sh", "changelog-section.sh"):
        shutil.copy(REPO / "scripts" / name, work / "scripts" / name)
    (work / "deploy").mkdir()
    mf = "null" if min_from is None else f'"{min_from}"'
    (work / "deploy" / "upgrade.json").write_text(f'{{"min_from": {mf}, "reason": null}}\n')
    for tag in tags:
        (work / "app.txt").write_text(tag + "\n")
        (work / "CHANGELOG.md").write_text(
            f"## [Unreleased]\n\n## [{tag[1:]}] — 2026-12-18\n\n- {tag}\n", encoding="utf-8"
        )
        run("git", "add", "-A", cwd=work)
        run("git", "commit", "-q", "-m", f"HTMLShare {tag[1:]}", cwd=work)
        run("git", "tag", "-a", tag, "-m", tag, cwd=work)
    run("git", "remote", "add", "origin", str(origin), cwd=work)
    run("git", "push", "-q", "origin", "main", "--tags", cwd=work)
    run("git", "remote", "set-url", "origin", str(origin), cwd=s.stack)
    return origin


def _old_commit(s):
    from conftest import run

    return run("git", "rev-parse", "HEAD", cwd=s.stack).stdout.strip()


def test_umzug_moves_to_unrelated_history(s):
    s.release("v0.38.0")
    s.clone(at="v0.38.0")
    old = _old_commit(s)
    _new_origin(s, "v0.39.0")
    p = s.deploy("v0.39.0", "--umzug")
    assert p.returncode == 0, p.stdout + p.stderr
    r = s.result(p)
    assert r["state"] == "succeeded" and r["from"] == "v0.38.0" and r["to"] == "v0.39.0"
    assert s.head_tag() == "v0.39.0"
    assert (s.state / "running_version").read_text().strip() == "0.39.0"
    from conftest import run

    assert run("git", "rev-parse", "umzug-alt", cwd=s.stack).stdout.strip() == old
    assert Path(r["backup"]).exists()


def test_unrelated_history_without_umzug_rejected(s):
    s.release("v0.38.0")
    s.clone(at="v0.38.0")
    _new_origin(s, "v0.39.0")
    p = s.deploy("v0.39.0")
    assert p.returncode == 2 and "kein Downgrade" in p.stderr
    assert (s.state / "running_version").exists() is False


def test_umzug_rejected_when_history_is_connected(s):
    s.release("v0.38.0")
    s.clone(at="v0.38.0")
    s.release("v0.39.0")
    p = s.deploy("v0.39.0", "--umzug")
    assert p.returncode == 2 and "eigener Historie" in p.stderr
    assert s.head_tag() == "v0.38.0"


def test_umzug_cannot_downgrade(s):
    s.release("v0.38.0")
    s.clone(at="v0.38.0")
    # Ein abgelehnter Versuch hat die Tags schon vom neuen Repo geholt; danach
    # steht auf HEAD kein Tag mehr, und die Version kommt aus /healthz.
    (s.state / "running_version").write_text("0.38.0\n")
    _new_origin(s, "v0.37.0", "v0.38.0")
    for tag in ("v0.37.0", "v0.38.0"):
        p = s.deploy(tag, "--umzug")
        assert p.returncode == 2 and "nicht neuer" in p.stderr, tag


def test_umzug_respects_step(s):
    s.release("v0.38.0")
    s.clone(at="v0.38.0")
    _new_origin(s, "v0.39.0", min_from="0.38.5")
    p = s.deploy("v0.39.0", "--umzug")
    assert p.returncode == 2 and "Zwischenstopp nötig: erst v0.38.5" in p.stderr


def test_umzug_respects_pin_and_channel(s):
    s.release("v0.38.0")
    s.clone(at="v0.38.0")
    (s.state / "running_version").write_text("0.38.0\n")
    _new_origin(s, "v0.39.0-rc1", "v0.39.0")
    p = s.deploy("v0.39.0-rc1", "--umzug")
    assert p.returncode == 2 and "Vorabversion" in p.stderr
    s.write_conf(PINNED="v0.38.0")
    p = s.deploy("v0.39.0", "--umzug")
    assert p.returncode == 2 and "festgesetzt" in p.stderr


def test_umzug_needs_target(s):
    s.release("v0.38.0")
    s.clone(at="v0.38.0")
    p = s.deploy("--umzug")
    assert p.returncode == 2 and "Zielversion" in p.stderr


def test_umzug_reads_running_version_from_healthz_without_tag(s):
    s.release("v0.38.0")
    s.clone()
    from conftest import run

    run("git", "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", "HEAD~1", cwd=s.stack)
    (s.state / "running_version").write_text("0.38.0\n")
    _new_origin(s, "v0.39.0")
    p = s.deploy("v0.39.0", "--umzug")
    assert p.returncode == 0, p.stdout + p.stderr
    assert s.result(p)["from"] == "v0.38.0"


def test_umzug_failed_start_rolls_back_to_old_commit(s):
    s.release("v0.38.0")
    s.clone(at="v0.38.0")
    old = _old_commit(s)
    _new_origin(s, "v0.39.0")
    (s.state / "broken").write_text("0.39.0")
    p = s.deploy("v0.39.0", "--umzug")
    assert p.returncode == 3, p.stdout + p.stderr
    assert s.result(p)["state"] == "rolled_back"
    assert _old_commit(s) == old
    assert (s.state / "running_version").read_text().strip() == "0.38.0"


# --- Fertige Images (PULL_IMAGES, IMAGE_BASE) ----------------------------------


def test_pull_uses_default_image_base(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1")
    s.write_conf(PULL_IMAGES="1")
    p = s.deploy("v0.6.1")
    assert p.returncode == 0, p.stdout + p.stderr
    assert (s.state / "pulls").read_text().split() == [
        "pull", "ghcr.io/htmlshare-de/htmlshare", "ghcr.io/htmlshare-de/htmlshare-renderer", "v0.6.1",
    ]


def test_pull_uses_image_base_from_conf(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1")
    s.write_conf(PULL_IMAGES="1", IMAGE_BASE="registry.example.org/schule/htmlshare")
    p = s.deploy("v0.6.1")
    assert p.returncode == 0, p.stdout + p.stderr
    assert (s.state / "pulls").read_text().split()[1:3] == [
        "registry.example.org/schule/htmlshare", "registry.example.org/schule/htmlshare-renderer",
    ]


def test_pull_failure_builds_locally(s):
    s.release("v0.6.0")
    s.clone(at="v0.6.0")
    s.release("v0.6.1")
    s.write_conf(PULL_IMAGES="1", IMAGE_BASE="registry.example.org/fehlt")
    (s.state / "pull_fails").write_text("1")
    p = s.deploy("v0.6.1")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "registry.example.org/fehlt nicht erreichbar" in p.stdout
    assert "up -d --build" in (s.state / "log").read_text()
