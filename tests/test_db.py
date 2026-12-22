from __future__ import annotations

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext

from jobintel.db.engine import current_revision, get_engine, upgrade_to_head
from jobintel.db.schema import metadata


def test_migrations_build_every_table(tmp_settings):
    upgrade_to_head(tmp_settings)
    tables = set(sa.inspect(get_engine(tmp_settings)).get_table_names())
    assert set(metadata.tables) <= tables
    assert current_revision(tmp_settings) is not None


def test_migrations_match_schema(tmp_settings):
    """Fails when db/schema.py changed without a new migration."""
    upgrade_to_head(tmp_settings)
    with get_engine(tmp_settings).connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), metadata)
    assert diff == []


def test_upgrade_is_idempotent(tmp_settings):
    upgrade_to_head(tmp_settings)
    upgrade_to_head(tmp_settings)


def test_tenant_defaults_and_constraints(tmp_settings):
    upgrade_to_head(tmp_settings)
    from jobintel.db.schema import company, opportunity

    engine = get_engine(tmp_settings)
    now = sa.func.now()
    base = {"title_key": "backend", "role_family": "backend", "first_seen_at": now, "last_seen_at": now}
    with engine.begin() as conn:
        cid = conn.execute(sa.insert(company).values(key="acme", name="Acme")).inserted_primary_key[0]
        assert conn.execute(sa.select(company.c.tenant_id)).scalar_one() == "local"
        conn.execute(sa.insert(opportunity).values(company_id=cid, title="Backend", tier="A", **base))

    with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
        conn.execute(sa.insert(opportunity).values(company_id=cid, title="X", tier="Z", **(base | {"title_key": "x"})))
