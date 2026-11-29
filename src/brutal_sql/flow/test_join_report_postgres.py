"""Definition of done for ANT-40: the join tree count report on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import JoinCountRow, count_join_trees, format_join_counts
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee

pytestmark = pytest.mark.postgres

EXPECTED = [
    JoinCountRow(1, 5, 5, 0, 0, 0),
    JoinCountRow(2, 23, 5, 6, 6, 6),
    JoinCountRow(3, 73, 6, 29, 25, 25),
    JoinCountRow(4, 119, 5, 58, 44, 44),
    JoinCountRow(5, 96, 3, 49, 35, 35),
]


def test_report_for_five_tables_is_exactly_the_expected_table(
    joins_shop_schema: ConnectionSettings,
) -> None:
    rows = count_join_trees(shop_without_employee(joins_shop_schema), 5)
    assert rows == EXPECTED
    assert format_join_counts(rows).split("\n")[-1].split() == ["All", "316"]


def test_two_tables_gives_only_the_first_two_rows(
    joins_shop_schema: ConnectionSettings,
) -> None:
    rows = count_join_trees(shop_without_employee(joins_shop_schema), 2)
    assert rows == EXPECTED[:2]
    assert len(format_join_counts(rows).split("\n")) == 4
