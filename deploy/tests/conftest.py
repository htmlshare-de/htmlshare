"""Gemeinsame Fixtures für die Tests von scripts/deploy.sh und deploy/updater.

Wegwerf-Repo (origin + Arbeitskopie) mit Versions-Tags, Klon als
Stack-Verzeichnis, Attrappen für docker/curl/sleep aus ``fakebin/``.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FAKEBIN = Path(__file__).resolve().parent / "fakebin"
EMAIL = "release@example.org"

NEEDS_POSIX = pytest.mark.skipif(
    shutil.which("sh") is None or os.name == "nt",
    reason="braucht POSIX-sh",
)


def run(*args, cwd, env=None, check=True):
    return subprocess.run(
        args, cwd=cwd, env=env, check=check, text=True, capture_output=True
    )


class Stack:
    """Origin-Repo, Klon als Stack-Verzeichnis und Attrappen."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.origin = tmp / "origin.git"
        self.work = tmp / "work"
        self.stack = tmp / "stack"
        self.state = tmp / "state"
        self.etc = tmp / "etc"
        self.state.mkdir()
        self.etc.mkdir()
        for f in FAKEBIN.iterdir():
            f.chmod(f.stat().st_mode | stat.S_IEXEC)
        self.conf = self.etc / "inst.conf"
        self.write_conf()

        run("git", "init", "-q", "--bare", "-b", "main", str(self.origin), cwd=tmp)
        run("git", "init", "-q", "-b", "main", str(self.work), cwd=tmp)
        self.git("config", "user.email", EMAIL)
        self.git("config", "user.name", "Release")
        # Die echten Skripte in das Wegwerf-Repo übernehmen.
        (self.work / "scripts").mkdir()
        for name in ("deploy.sh", "lib-versions.sh", "changelog-section.sh"):
            shutil.copy(REPO / "scripts" / name, self.work / "scripts" / name)
        (self.work / "deploy").mkdir()
        self.set_min_from(None)
        (self.work / "app.txt").write_text("0\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "start")
        self.git("remote", "add", "origin", str(self.origin))
        self.git("push", "-q", "origin", "main")

    # --- Hilfen -------------------------------------------------------------

    def git(self, *args):
        return run("git", *args, cwd=self.work)

    def write_conf(self, **kw):
        values = {
            "CHANNEL": "stable",
            "PINNED": "",
            "BACKUP_DIR": str(self.tmp / "backups"),
            "HEALTH_TIMEOUT": "6",
            "STACK_DIR": str(self.stack),
            "STATE_DIR": str(self.tmp / "updater-state"),
            "QUEUE_DIR": str(self.tmp / "queue"),
            "AUTO_UPDATE": "0",
        }
        values.update(kw)
        self.conf.write_text("".join(f'{k}="{v}"\n' for k, v in values.items()))

    def set_min_from(self, value):
        mf = "null" if value is None else f'"{value}"'
        (self.work / "deploy" / "upgrade.json").write_text(
            f'{{"min_from": {mf}, "reason": null}}\n'
        )

    def release(self, tag: str, *, min_from=None, branch=None, annotated=True):
        """Commit auf main (oder einem Zweig), Tag setzen, pushen."""
        if branch:
            self.git("checkout", "-q", "-B", branch)
        self.set_min_from(min_from)
        (self.work / "app.txt").write_text(tag + "\n")
        version = tag[1:]
        if "-rc" in version:
            log = f"## [Unreleased]\n\n### Added\n\n- Vorab {tag}\n"
        else:
            log = f"## [Unreleased]\n\n## [{version}] — 2026-11-07\n\n### Fixed\n\n- Fix in {tag}\n"
        (self.work / "CHANGELOG.md").write_text(log, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"release {tag}")
        if annotated:
            self.git("tag", "-a", tag, "-m", tag)
        else:
            self.git("tag", tag)
        self.git("push", "-q", "origin", "HEAD:" + (branch or "main"), tag)
        if branch:
            self.git("checkout", "-q", "main")

    def clone(self, at: str | None = None):
        run("git", "clone", "-q", str(self.origin), str(self.stack), cwd=self.tmp)
        if at:
            run("git", "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", at, cwd=self.stack)
        (self.stack / ".env").write_text("COMPOSE_PROJECT_NAME=inst\nAPP_PORT=8000\n")

    def env(self) -> dict:
        env = dict(os.environ)
        env.update(
            PATH=f"{FAKEBIN}:{env['PATH']}",
            FAKE_STATE=str(self.state),
            HTMLSHARE_UPDATER_CONF=str(self.conf),
            HTMLSHARE_UPDATER_LIB=str(REPO / "scripts"),
            HOME=str(self.tmp),
        )
        return env

    def deploy(self, *args):
        return run("sh", "scripts/deploy.sh", *args, cwd=self.stack, env=self.env(), check=False)

    def updater(self, *args):
        return run(
            "sh", str(REPO / "deploy" / "updater" / "htmlshare-updater"), "inst", *args,
            cwd=self.tmp, env=self.env(), check=False,
        )

    def head_tag(self) -> str:
        return run("git", "describe", "--tags", "--exact-match", "HEAD", cwd=self.stack, check=False).stdout.strip()

    def result(self, proc) -> dict:
        line = [l for l in proc.stdout.splitlines() if l.startswith("[deploy] RESULT")][-1]
        head, _, message = line.partition(" message=")
        out = dict(p.split("=", 1) for p in head.split()[2:])
        out["message"] = message
        return out


@pytest.fixture
def s(tmp_path) -> Stack:
    st = Stack(tmp_path)
    (st.state / "db_running").write_text("1")
    (st.state / "alembic").write_text("rev-1\n")
    return st


