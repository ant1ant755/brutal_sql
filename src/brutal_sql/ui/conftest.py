"""Fixtures for the UI tests: the read-only user can read joins_shop.

The pages run generated SQL only as the least-privilege reader (ANT-109).
The joins_shop schema is made again for each test session, which drops the
reader's grants, so every UI test that uses joins_shop_schema gets them
back first. Tests without joins_shop_schema never touch the database.
"""

import pytest

from brutal_sql.db.read_only_settings import read_only_settings_from_environment
from brutal_sql.db.read_only_user import ensure_read_only_user

READER_SCHEMA = "joins_shop"


@pytest.fixture(autouse=True)
def reader_reads_joins_shop(request: pytest.FixtureRequest) -> None:
    """Grant the reader SELECT on joins_shop when the test uses that schema.

    Fails (never skips) when the read-only user is not set in .env.
    """
    if "joins_shop_schema" not in request.fixturenames:
        return
    admin = request.getfixturevalue("joins_shop_schema")
    reader = read_only_settings_from_environment(READER_SCHEMA)
    if reader is None:
        pytest.fail(
            "set BRUTAL_SQL_READ_ONLY_USER and BRUTAL_SQL_READ_ONLY_PASSWORD in .env",
            pytrace=False,
        )
    ensure_read_only_user(admin, reader, [READER_SCHEMA])
