"""Definition of done for ANT-76: joins_shop has no sentence collisions.

The annotated joins_shop at ANT-61's caps (5 tables, 2 attribute phrases,
2 group columns, 2 aggregates). Never skipped: start the database with
`docker compose up -d`.
"""

import pytest

from brutal_sql.candidates import build_candidates, check_candidates, describe_check
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop

pytestmark = pytest.mark.postgres


def test_joins_shop_has_no_sentence_collisions(
    joins_shop_schema: ConnectionSettings,
) -> None:
    built = build_candidates(annotated_shop(joins_shop_schema), 5, 2, 2, 2)
    check = check_candidates(built)
    assert check.collision_count == 0, describe_check(check, examples=20)
    assert len(check.candidates) == len(built) - check.duplicates_dropped
    assert len(check.candidates) > 1000
