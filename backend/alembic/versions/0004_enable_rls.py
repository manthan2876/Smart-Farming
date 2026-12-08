"""Enable PostgreSQL Row Level Security (RLS) on all public tables.

Revision ID: 0004_enable_rls
Revises: 0003_supabase_auth_sync
"""

from __future__ import annotations

import re

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0004_enable_rls"
down_revision = "0003_supabase_auth_sync"
branch_labels = None
depends_on = None

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_POLICY_NAME = "service_role_full_access"


def _has_service_role(bind: sa.engine.Connection) -> bool:
    try:
        return bool(
            bind.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = 'service_role';")).scalar()
        )
    except Exception:
        return False


def _public_tables(bind: sa.engine.Connection) -> list[str]:
    inspector = inspect(bind)
    return sorted(
        tbl for tbl in inspector.get_table_names(schema="public") if _SAFE_IDENT_RE.fullmatch(tbl)
    )


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    has_service_role = _has_service_role(bind)
    for table in _public_tables(bind):
        op.execute(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY;')
        if has_service_role:
            op.execute(f'DROP POLICY IF EXISTS "{_POLICY_NAME}" ON public."{table}";')
            op.execute(
                f'CREATE POLICY "{_POLICY_NAME}" ON public."{table}" '
                "FOR ALL TO service_role USING (true) WITH CHECK (true);"
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    has_service_role = _has_service_role(bind)
    for table in _public_tables(bind):
        if has_service_role:
            op.execute(f'DROP POLICY IF EXISTS "{_POLICY_NAME}" ON public."{table}";')
        op.execute(f'ALTER TABLE public."{table}" DISABLE ROW LEVEL SECURITY;')
