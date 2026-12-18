"""Ordner anlegen — gemeinsam für REST (``routers/folders.py``) und MCP
(``services/mcp_tools.py``), damit Tiefengrenze und Eigentum nur einmal
geprüft werden. Audit und Commit macht der Aufrufer.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..exceptions import AppError, NotFound
from ..models import Folder
from ..schemas.folder import MAX_FOLDER_DEPTH

NAME_MAX = 120


def own_folder(db: Session, user_id: int, fid: int) -> Folder:
    """Eigener, nicht gelöschter Ordner — sonst 404."""
    folder = db.execute(
        select(Folder).where(
            Folder.id == fid, Folder.user_id == user_id, Folder.deleted_at.is_(None)
        )
    ).scalar_one_or_none()
    if folder is None:
        raise NotFound("folder", "Ordner nicht gefunden.")
    return folder


def depth_of(db: Session, fid: int | None) -> int:
    """Tiefe eines Ordners (oberste Ebene = 0, ``None`` = -1)."""
    if fid is None:
        return -1
    depth = 0
    cur: int | None = fid
    seen: set[int] = set()
    while cur is not None:
        if cur in seen:
            raise AppError(500, "FOLDER_CYCLE_DETECTED", "Ordnerstruktur defekt.")
        seen.add(cur)
        if len(seen) > MAX_FOLDER_DEPTH + 5:
            raise AppError(400, "FOLDER_DEPTH_EXCEEDED", "Ordner zu tief verschachtelt.")
        parent = db.execute(
            select(Folder.parent_id).where(Folder.id == cur)
        ).scalar_one_or_none()
        if parent is None:
            return depth
        depth += 1
        cur = parent
    return depth


def create(db: Session, user_id: int, name: str, parent_id: int | None) -> Folder:
    """Legt einen Ordner an (``flush``, kein Commit)."""
    if parent_id is not None:
        own_folder(db, user_id, parent_id)
        if depth_of(db, parent_id) + 1 >= MAX_FOLDER_DEPTH:
            raise AppError(
                400, "FOLDER_DEPTH_EXCEEDED",
                f"Maximale Ordner-Tiefe von {MAX_FOLDER_DEPTH} Ebenen erreicht.",
            )
    folder = Folder(user_id=user_id, parent_id=parent_id, name=name.strip())
    db.add(folder)
    db.flush()
    return folder
