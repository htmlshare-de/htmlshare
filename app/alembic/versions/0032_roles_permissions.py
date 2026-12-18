"""Rollen und Berechtigungen: Superadmin, Rechte-Katalog, Abweichung je Konto.

Siehe ADR 0009.

Hin:

1. ``users.role`` erlaubt zusätzlich ``superadmin``.
2. Alle heutigen Admins werden Superadmin (sie dürfen heute alles — am ersten
   Tag ändert sich nichts; herabgestuft wird danach bewusst).
3. Neue Tabelle ``user_permissions`` (Abweichung je Konto).
4. Nur auf Bestandsinstanzen (``role_scopes`` hat schon Zeilen; eine
   Neuinstallation befüllt ``seed_initial`` aus dem Katalog): Funktionen und
   Token-Rechte für ``admin`` und ``teacher`` an (heute für alle erreichbar),
   Verwaltungsrechte für ``admin`` an (ohne „Inhalte anderer“). Die
   Admin-Scopes ``audit:read``/``users:admin``/``settings:admin`` verlieren
   ihre Rollen-Zeilen — sie sind jetzt Standard aus.
5. Diese drei Scopes werden aus allen bestehenden Tokens gestrichen (sie
   haben nie gewirkt); Audit ``token.scopes_migrated`` je Token.
6. Einstellungen: Token-Grenzen 0 (wie heute: unbefristet, keine Höchstzahl),
   ``superadmin_2fa_policy`` = bisherige ``admin_2fa_policy``,
   ``permissions_known_keys`` = Katalog dieses Stands.

Die Schlüssellisten stehen fest hier, nicht aus dem Code importiert.

Rückweg: Superadmins werden wieder Admins, die neuen Zeilen und Einstellungen
verschwinden, ``can_update`` ist unverändert. Gestrichene Token-Scopes kommen
nicht zurück (sie hatten keine Wirkung).

Revision ID: 0032
Revises: 0031
Create Date: 2026-11-08
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: Union[str, Sequence[str], None] = "0031"
branch_labels = None
depends_on = None

FEATURE_KEYS = (
    "feature.pages",
    "feature.folders_tags",
    "feature.shares",
    "feature.custom_slug",
    "feature.stats",
    "feature.export_import",
    "feature.github",
    "feature.transfers",
    "feature.responses",
    "feature.scorm",
    "feature.backups",
    "feature.autobackup",
    "feature.ki_prompt",
    "feature.previews",
    "tokens.create",
    "tokens.mcp",
)
ADMIN_KEYS = (
    "admin.users",
    "admin.user_permissions",
    "admin.signup_codes",
    "admin.permissions",
    "admin.audit",
    "admin.settings",
    "admin.communication",
)
API_SCOPES = (
    "pages:read", "pages:write", "pages:upload", "folders:read", "folders:write",
    "tags:read", "tags:write", "stats:read", "transfers:read", "transfers:write",
)
ADMIN_SCOPES = (
    "users:admin", "permissions:admin", "settings:admin", "audit:read",
    "signups:admin", "notices:admin", "system:admin",
)
OLD_ADMIN_SCOPES = ("audit:read", "users:admin", "settings:admin")
OTHER_KEYS = (
    "admin.content_others", "system.settings", "system.permissions",
    "system.superadmins", "system.updates", "system.maintenance",
)
KNOWN_KEYS = sorted(FEATURE_KEYS + ADMIN_KEYS + API_SCOPES + ADMIN_SCOPES + OTHER_KEYS)

NEW_SETTINGS = (
    "api_token_max_days_teacher",
    "api_token_max_days_admin",
    "api_token_max_active_teacher",
    "api_token_max_active_admin",
    "superadmin_2fa_policy",
    "permissions_known_keys",
    "permissions_new_keys",
)


def _put(conn, key: str, value) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO app_settings (key, value) VALUES (:k, CAST(:v AS jsonb)) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        ),
        {"k": key, "v": json.dumps({"v": value})},
    )


def _role_check_names(conn) -> list[str]:
    return list(
        conn.execute(
            sa.text(
                "SELECT conname FROM pg_constraint "
                "WHERE conrelid = 'users'::regclass AND contype = 'c' "
                "AND pg_get_constraintdef(oid) LIKE '%role%'"
            )
        ).scalars()
    )


def _set_role_check(conn, roles: str) -> None:
    for name in _role_check_names(conn):
        op.drop_constraint(op.f(name), "users", type_="check")
    op.create_check_constraint(op.f("ck_users_role"), "users", f"role IN ({roles})")


def upgrade() -> None:
    conn = op.get_bind()
    _set_role_check(conn, "'superadmin','admin','teacher'")
    conn.execute(sa.text("UPDATE users SET role = 'superadmin' WHERE role = 'admin'"))

    op.create_table(
        "user_permissions",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name=op.f("fk_user_permissions_user_id_users")
            ),
            nullable=False,
        ),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column(
            "set_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "set_by",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name=op.f("fk_user_permissions_set_by_users")
            ),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("user_id", "key", name=op.f("pk_user_permissions")),
    )

    existing = conn.execute(sa.text("SELECT 1 FROM role_scopes LIMIT 1")).first() is not None
    if existing:
        insert = sa.text(
            "INSERT INTO role_scopes (role, scope) VALUES (:r, :s) ON CONFLICT DO NOTHING"
        )
        for role in ("admin", "teacher"):
            for key in FEATURE_KEYS:
                conn.execute(insert, {"r": role, "s": key})
        for key in ADMIN_KEYS:
            conn.execute(insert, {"r": "admin", "s": key})
        conn.execute(
            sa.text("DELETE FROM role_scopes WHERE scope = ANY(:s)"),
            {"s": list(OLD_ADMIN_SCOPES)},
        )
        _put(conn, "permissions_known_keys", KNOWN_KEYS)
        _put(conn, "permissions_new_keys", [])
        for role in ("teacher", "admin"):
            _put(conn, f"api_token_max_days_{role}", 0)
            _put(conn, f"api_token_max_active_{role}", 0)
        policy = conn.execute(
            sa.text("SELECT value FROM app_settings WHERE key = 'admin_2fa_policy'")
        ).scalar_one_or_none()
        if isinstance(policy, dict) and policy.get("v") in ("off", "optional", "required"):
            _put(conn, "superadmin_2fa_policy", policy["v"])

    rows = conn.execute(
        sa.text(
            "SELECT id, user_id, scopes FROM api_tokens "
            "WHERE scopes ?| CAST(:s AS text[])"
        ),
        {"s": list(OLD_ADMIN_SCOPES)},
    ).all()
    for token_id, user_id, scopes in rows:
        kept = [s for s in (scopes or []) if s not in OLD_ADMIN_SCOPES]
        removed = sorted(set(scopes or []) & set(OLD_ADMIN_SCOPES))
        conn.execute(
            sa.text("UPDATE api_tokens SET scopes = CAST(:sc AS jsonb) WHERE id = :id"),
            {"sc": json.dumps(kept), "id": token_id},
        )
        conn.execute(
            sa.text(
                "INSERT INTO audit_log (action, actor_user_id, target_type, target_id, payload) "
                "VALUES ('token.scopes_migrated', NULL, 'api_token', :id, CAST(:p AS jsonb))"
            ),
            {"id": token_id, "p": json.dumps({"removed": removed, "via": "migration"})},
        )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE users SET role = 'admin' WHERE role = 'superadmin'"))
    _set_role_check(conn, "'admin','teacher'")
    op.drop_table("user_permissions")
    conn.execute(
        sa.text("DELETE FROM role_scopes WHERE scope = ANY(:s)"),
        {"s": list(FEATURE_KEYS + ADMIN_KEYS + ADMIN_SCOPES + OTHER_KEYS)},
    )
    # Vorher hatte die Rolle Admin alle Scopes des alten Katalogs.
    if conn.execute(sa.text("SELECT 1 FROM role_scopes LIMIT 1")).first() is not None:
        for scope in OLD_ADMIN_SCOPES:
            conn.execute(
                sa.text(
                    "INSERT INTO role_scopes (role, scope) VALUES ('admin', :s) "
                    "ON CONFLICT DO NOTHING"
                ),
                {"s": scope},
            )
    conn.execute(
        sa.text("DELETE FROM app_settings WHERE key = ANY(:k)"),
        {"k": list(NEW_SETTINGS) + ["admin_api_enabled", "admin_token_max_days"]},
    )
