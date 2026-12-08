"""query_rows runs SQL in a read-only transaction (ANT-78 review).

The Ask page runs SQL read from the work folder's candidates file, so a
write must be refused by the database. Never skipped: start the database
with `docker compose up -d`.
"""

from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, text

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.ui import aggregation_section

pytestmark = pytest.mark.postgres


def customer_count(settings: ConnectionSettings) -> int:
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            query = text("SELECT count(*) FROM joins_shop.customer")
            return connection.execute(query).scalar_one()
    finally:
        engine.dispose()


def test_a_select_returns_its_rows(joins_shop_schema: ConnectionSettings) -> None:
    rows = aggregation_section.query_rows(
        "joins_shop", "SELECT id FROM joins_shop.customer ORDER BY id"
    )
    assert rows == (["id"], [(1,), (2,), (3,)])


def test_a_write_is_refused_and_changes_nothing(
    joins_shop_schema: ConnectionSettings,
) -> None:
    before = customer_count(joins_shop_schema)
    insert = "INSERT INTO joins_shop.customer VALUES (99, 'Eve', 'NL') RETURNING id"
    with patch.object(aggregation_section.st, "error") as shown:
        assert aggregation_section.query_rows("joins_shop", insert) is None
    message = shown.call_args.args[0]
    assert "read-only transaction" in message
    secrets = (joins_shop_schema.username, joins_shop_schema.password)
    assert not any(secret in message for secret in secrets), "credentials shown"
    assert customer_count(joins_shop_schema) == before
