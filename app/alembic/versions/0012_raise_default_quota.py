"""Per-User-Default-Quota 100 → 500 MB (inkl. Bestandskonten).

Der Struktur-Import (ZIP → viele Seiten) macht 100 MB zu knapp. Neue User
bekommen 500 MB über den Code-Default (admin.py / setup.py). Diese Migration
zieht **Bestandskonten** nach — aber nur jene, die noch auf dem alten
Standard 100 stehen. Manuell gesetzte Werte (z.B. 0 für gesperrte Konten
oder individuell erhöhte Kontingente) bleiben unangetastet.

Revision ID: 0012
Revises: 0011
Create Date: 2026-06-10
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: Union[str, Sequence[str], None] = "0011"
branch_labels = None
depends_on = None

_OLD_DEFAULT = 100
_NEW_DEFAULT = 500


def upgrade() -> None:
    op.execute(
        sa.text("UPDATE users SET storage_mb = :new WHERE storage_mb = :old").bindparams(
            new=_NEW_DEFAULT, old=_OLD_DEFAULT
        )
    )


def downgrade() -> None:
    # Best-effort: nur die durch upgrade() angehobenen Konten zurücksetzen.
    op.execute(
        sa.text("UPDATE users SET storage_mb = :old WHERE storage_mb = :new").bindparams(
            old=_OLD_DEFAULT, new=_NEW_DEFAULT
        )
    )
