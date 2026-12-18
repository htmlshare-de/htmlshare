"""Folders-API (`/api/v1/folders`) — Tree, CRUD, Soft-Delete, Folder-Stats.

Sharing-Endpunkte (Liste, Anlegen, QR + Embed pro Share) leben unter
``/api/v1/folder-shares``. Stats hingegen aggregieren über alle Shares hinweg
und liegen deshalb auf Folder-Ebene (siehe ``folder_stats`` unten).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_feature, require_scope
from ..exceptions import AppError, NotFound
from ..models import AccessLog, Folder, Page
from ..schemas import Envelope, envelope
from ..schemas.folder import (
    MAX_FOLDER_DEPTH,
    BreadcrumbItem,
    FolderCreate,
    FolderDeleteRequest,
    FolderNode,
    FolderOut,
    FolderTreePreviewFolder,
    FolderTreePreviewOut,
    FolderTreePreviewPage,
    FolderUpdate,
)
from ..schemas.page import StatsOut, StatsPoint
from ..services import audit, relink, shares as shares_service
from ..services import folders as folders_service

router = APIRouter(prefix="/api/v1/folders", tags=["folders"])


def _own_folder(db: Session, user_id: int, fid: int) -> Folder:
    folder = db.execute(
        select(Folder).where(
            Folder.id == fid, Folder.user_id == user_id, Folder.deleted_at.is_(None)
        )
    ).scalar_one_or_none()
    if folder is None:
        raise NotFound("folder", "Ordner nicht gefunden.")
    return folder


def _annotate(folder: Folder, agg: dict | None) -> FolderOut:
    base = FolderOut.model_validate(folder)
    if agg:
        base.share_count = agg["share_count"]
        base.public_share_count = agg["public_share_count"]
        base.primary_share_slug = agg["primary_share_slug"]
        base.primary_share_id = agg["primary_share_id"]
    return base


def _annotate_node(folder: Folder, agg: dict | None) -> FolderNode:
    base = FolderNode.model_validate(folder)
    if agg:
        base.share_count = agg["share_count"]
        base.public_share_count = agg["public_share_count"]
        base.primary_share_slug = agg["primary_share_slug"]
        base.primary_share_id = agg["primary_share_id"]
    return base


def _build_tree(
    rows: list[Folder], share_map: dict[int, dict]
) -> list[FolderNode]:
    by_id: dict[int, FolderNode] = {
        r.id: _annotate_node(r, share_map.get(r.id)) for r in rows
    }
    roots: list[FolderNode] = []
    for r in rows:
        node = by_id[r.id]
        if r.parent_id and r.parent_id in by_id:
            by_id[r.parent_id].children.append(node)
        else:
            roots.append(node)
    return roots


@router.get("", response_model=Envelope[list[FolderNode]])
def list_folders(
    user: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    rows = db.execute(
        select(Folder).where(
            Folder.user_id == user.id, Folder.deleted_at.is_(None)
        ).order_by(Folder.name)
    ).scalars().all()
    share_map = shares_service.folder_share_aggregates(db, [r.id for r in rows])
    tree = _build_tree(rows, share_map)
    _sum_relink(db, user.id, tree)
    return envelope(tree)


def _sum_relink(db: Session, user_id: int, roots: list[FolderNode]) -> None:
    """``relink_pending`` je Ordner = Summe über alle Seiten im Teilbaum."""
    direct = dict(
        db.execute(
            select(Page.folder_id, func.sum(Page.relink_pending))
            .where(
                Page.user_id == user_id,
                Page.deleted_at.is_(None),
                Page.relink_pending > 0,
                Page.folder_id.is_not(None),
            )
            .group_by(Page.folder_id)
        ).all()
    )
    if not direct:
        return

    def walk(node: FolderNode) -> int:
        total = int(direct.get(node.id, 0)) + sum(walk(c) for c in node.children)
        node.relink_pending = total
        return total

    for r in roots:
        walk(r)


_depth_of = folders_service.depth_of


@router.post("", response_model=Envelope[FolderOut], status_code=201, dependencies=[Depends(require_feature("feature.folders_tags"))])
def create_folder(
    payload: FolderCreate,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("folders:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    folder = folders_service.create(db, user.id, payload.name, payload.parent_id)
    audit.write(
        db,
        action="folder.create",
        actor_user_id=user.id,
        target_type="folder",
        target_id=folder.id,
        payload={"name": folder.name, "parent_id": folder.parent_id},
        request=request,
    )
    db.commit()
    db.refresh(folder)
    return envelope(_annotate(folder, None))


@router.put("/{fid}", response_model=Envelope[FolderOut], dependencies=[Depends(require_feature("feature.folders_tags"))])
def update_folder(
    fid: int,
    payload: FolderUpdate,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("folders:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Partial-Update der Stammdaten (Name + Parent). Sharing wandert auf
    ``PUT /api/v1/folder-shares/{share_id}``.
    """
    folder = _own_folder(db, user.id, fid)
    fields = payload.model_fields_set
    changes: dict = {}

    if "name" in fields and payload.name is not None:
        folder.name = payload.name.strip()
        changes["name"] = folder.name
    if "parent_id" in fields:
        if payload.parent_id is not None:
            if payload.parent_id == folder.id:
                raise AppError(
                    400, "FOLDER_INVALID_PARENT",
                    "Ordner kann nicht sein eigenes Parent sein.",
                )
            _own_folder(db, user.id, payload.parent_id)
            own_subtree = set(_descendant_ids(db, folder.id))
            if payload.parent_id in own_subtree:
                raise AppError(
                    400, "FOLDER_CYCLE",
                    "Ordner kann nicht in seinen eigenen Unterbaum verschoben werden.",
                )
            parent_depth = _depth_of(db, payload.parent_id)
            own_subtree_depth = _max_subtree_depth(db, folder.id)
            if parent_depth + 1 + own_subtree_depth >= MAX_FOLDER_DEPTH:
                raise AppError(
                    400, "FOLDER_DEPTH_EXCEEDED",
                    f"Verschieben würde maximale Tiefe von {MAX_FOLDER_DEPTH} überschreiten.",
                )
        folder.parent_id = payload.parent_id
        changes["parent_id"] = folder.parent_id

    folder.updated_at = datetime.now(timezone.utc)
    if changes:
        audit.write(
            db,
            action="folder.update",
            actor_user_id=user.id,
            target_type="folder",
            target_id=folder.id,
            payload={"changes": changes},
            request=request,
        )
    db.commit()
    db.refresh(folder)
    share_map = shares_service.folder_share_aggregates(db, [folder.id])
    return envelope(_annotate(folder, share_map.get(folder.id)))


def _descendant_ids(db: Session, root_id: int) -> list[int]:
    out = [root_id]
    stack = [root_id]
    while stack:
        cur = stack.pop()
        children = db.execute(
            select(Folder.id).where(
                Folder.parent_id == cur, Folder.deleted_at.is_(None)
            )
        ).scalars().all()
        out.extend(children)
        stack.extend(children)
    return out


def _max_subtree_depth(db: Session, root_id: int) -> int:
    max_d = 0
    frontier: list[tuple[int, int]] = [(root_id, 0)]
    while frontier:
        next_frontier: list[tuple[int, int]] = []
        for fid, d in frontier:
            children = db.execute(
                select(Folder.id).where(
                    Folder.parent_id == fid, Folder.deleted_at.is_(None)
                )
            ).scalars().all()
            for cid in children:
                next_frontier.append((cid, d + 1))
                if d + 1 > max_d:
                    max_d = d + 1
        frontier = next_frontier
    return max_d


def _breadcrumb_segments(db: Session, user_id: int, fid: int) -> list[BreadcrumbItem]:
    segments: list[BreadcrumbItem] = []
    cur: int | None = fid
    hops = 0
    while cur is not None:
        hops += 1
        if hops > MAX_FOLDER_DEPTH + 5:
            raise AppError(400, "FOLDER_DEPTH_EXCEEDED", "Ordnerstruktur zu tief.")
        row = db.execute(
            select(Folder.id, Folder.name, Folder.parent_id).where(
                Folder.id == cur,
                Folder.user_id == user_id,
                Folder.deleted_at.is_(None),
            )
        ).first()
        if row is None:
            raise NotFound("folder", "Ordner nicht gefunden.")
        segments.append(BreadcrumbItem(id=row.id, name=row.name))
        cur = row.parent_id
    segments.reverse()
    return segments


@router.get("/{fid}/breadcrumb", response_model=Envelope[list[BreadcrumbItem]])
def folder_breadcrumb(
    fid: int,
    user: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    return envelope(_breadcrumb_segments(db, user.id, fid))


@router.get("/{fid}/tree-preview", response_model=Envelope[FolderTreePreviewOut])
def folder_tree_preview(
    fid: int,
    user: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Subtree + Pages für das selektive Lösch-Modal."""
    root = _own_folder(db, user.id, fid)
    ids = _descendant_ids(db, root.id)
    folders = db.execute(
        select(Folder.id, Folder.name, Folder.parent_id).where(
            Folder.id.in_(ids),
            Folder.user_id == user.id,
            Folder.deleted_at.is_(None),
        )
    ).all()
    folder_map: dict[int, dict] = {
        f.id: {"id": f.id, "name": f.name, "parent_id": f.parent_id}
        for f in folders
    }

    def path_for(fid_: int) -> str:
        parts: list[str] = []
        cur: int | None = fid_
        while cur is not None and cur in folder_map:
            parts.append(folder_map[cur]["name"])
            parent = folder_map[cur]["parent_id"]
            cur = parent if parent in folder_map else None
        parts.reverse()
        return " > ".join(parts)

    pages = db.execute(
        select(Page.id, Page.title, Page.folder_id).where(
            Page.folder_id.in_(ids),
            Page.user_id == user.id,
            Page.deleted_at.is_(None),
        )
    ).all()
    page_ids = [p.id for p in pages]
    share_map = shares_service.page_share_aggregates(db, page_ids)

    nodes: dict[int, FolderTreePreviewFolder] = {}
    for fid_, info in folder_map.items():
        nodes[fid_] = FolderTreePreviewFolder(
            id=fid_, name=info["name"], path=path_for(fid_),
            children=[], pages=[],
        )
    for fid_, info in folder_map.items():
        parent = info["parent_id"]
        if parent in nodes and fid_ != root.id:
            nodes[parent].children.append(nodes[fid_])
    for p in pages:
        owner = nodes.get(p.folder_id)
        if owner is None:
            continue
        agg = share_map.get(p.id) or {}
        owner.pages.append(
            FolderTreePreviewPage(
                id=p.id,
                title=p.title,
                path=owner.path,
                public_share_count=agg.get("public_share_count", 0),
            )
        )

    return envelope(FolderTreePreviewOut(root=nodes[root.id]))


@router.delete("/{fid}", status_code=204, dependencies=[Depends(require_feature("feature.folders_tags"))])
def delete_folder(
    fid: int,
    payload: FolderDeleteRequest,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("folders:write"))],
    db: Annotated[Session, Depends(get_db)],
    move_pages_to_root: bool | None = Query(default=None),
):
    """Selektives Soft-Delete eines Ordners und (optional) seiner Inhalte."""
    if move_pages_to_root is not None:
        raise AppError(
            410, "USE_BODY_INSTEAD",
            "Query-Param 'move_pages_to_root' ist abgelöst. Bitte JSON-Body senden.",
        )

    root = _own_folder(db, user.id, fid)
    all_folder_ids = _descendant_ids(db, root.id)
    all_folder_set = set(all_folder_ids)

    del_folders = set(payload.delete_folder_ids)
    if root.id not in del_folders:
        raise AppError(
            400, "FOLDER_ROOT_MUST_BE_DELETED",
            "Der geklickte Ordner muss in delete_folder_ids enthalten sein.",
        )
    if not del_folders.issubset(all_folder_set):
        raise AppError(
            400, "FOLDER_ID_OUT_OF_SCOPE",
            "Mindestens eine Folder-ID liegt nicht im Subtree.",
        )

    all_pages = db.execute(
        select(Page.id, Page.folder_id).where(
            Page.folder_id.in_(all_folder_ids),
            Page.user_id == user.id,
            Page.deleted_at.is_(None),
        )
    ).all()
    all_page_ids = {p.id for p in all_pages}
    del_pages = set(payload.delete_page_ids)
    if not del_pages.issubset(all_page_ids):
        raise AppError(
            400, "PAGE_ID_OUT_OF_SCOPE",
            "Mindestens eine Page-ID liegt nicht im Subtree.",
        )
    pages_in_deleted_folders = {p.id for p in all_pages if p.folder_id in del_folders}
    move_pages = pages_in_deleted_folders - del_pages

    survive_folders = all_folder_set - del_folders
    parent_lookup = dict(db.execute(
        select(Folder.id, Folder.parent_id).where(
            Folder.id.in_(all_folder_ids),
            Folder.user_id == user.id,
            Folder.deleted_at.is_(None),
        )
    ).all())
    reparent: list[dict] = []
    for sid in survive_folders:
        cur = parent_lookup.get(sid)
        while cur is not None and cur in del_folders:
            cur = parent_lookup.get(cur)
        original_parent = parent_lookup.get(sid)
        new_parent = cur
        if new_parent != original_parent:
            reparent.append({
                "id": sid, "old_parent": original_parent, "new_parent": new_parent,
            })

    now = datetime.now(timezone.utc)

    if del_pages:
        db.execute(
            Page.__table__.update()
            .where(Page.id.in_(del_pages))
            .values(deleted_at=now)
        )
    if move_pages:
        db.execute(
            Page.__table__.update()
            .where(Page.id.in_(move_pages))
            .values(folder_id=None)
        )
    for rec in reparent:
        db.execute(
            Folder.__table__.update()
            .where(Folder.id == rec["id"])
            .values(parent_id=rec["new_parent"], updated_at=now)
        )
    if del_folders:
        db.execute(
            Folder.__table__.update()
            .where(Folder.id.in_(del_folders))
            .values(deleted_at=now)
        )
    if del_pages:
        relink.refresh_user(db, user.id)

    audit.write(
        db,
        action="folder.delete",
        actor_user_id=user.id,
        target_type="folder",
        target_id=root.id,
        payload={
            "deleted_folder_ids": sorted(del_folders),
            "deleted_page_ids": sorted(del_pages),
            "moved_to_root_page_ids": sorted(move_pages),
            "reparented_folder_ids": reparent,
        },
        request=request,
    )
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Stats: aggregiert über alle Pages im Folder-Subtree, über alle Shares.
# Folder-Stats sind absichtlich auf Folder-Ebene (nicht Share-Ebene) — die
# Frage "wie aktiv war dieser Ordner?" zählt jeden Page-Aufruf egal über
# welche konkrete Share-URL er kam.
# ---------------------------------------------------------------------------

@router.get("/{fid}/stats", response_model=Envelope[StatsOut], dependencies=[Depends(require_feature("feature.stats"))])
def folder_stats(
    fid: int,
    user: Annotated[CurrentUser, Depends(require_scope("stats:read"))],
    db: Annotated[Session, Depends(get_db)],
    days: int = Query(30, ge=1, le=365),
):
    folder = _own_folder(db, user.id, fid)
    folder_ids = _descendant_ids(db, folder.id)
    page_ids = db.execute(
        select(Page.id).where(
            Page.folder_id.in_(folder_ids),
            Page.user_id == user.id,
            Page.deleted_at.is_(None),
        )
    ).scalars().all()
    if not page_ids:
        return envelope(StatsOut(total=0, days=days, series=[]))
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(AccessLog.accessed_at).where(
            AccessLog.page_id.in_(page_ids),
            AccessLog.accessed_at >= since,
        )
    ).scalars().all()
    buckets: dict[str, int] = defaultdict(int)
    for ts in rows:
        buckets[ts.date().isoformat()] += 1
    return envelope(
        StatsOut(
            total=len(rows),
            days=days,
            series=[StatsPoint(date=d, count=c) for d, c in sorted(buckets.items())],
        )
    )
