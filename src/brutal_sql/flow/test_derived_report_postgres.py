"""Definition of done for ANT-90 on joins_shop: the M4 count report and caps.

The annotated joins_shop (staff tables included) is extended with its
derived nodes (DERIVED_NODE_MAX_AGGS) and counted at DERIVED_DEFAULT_CAPS.
The expected counts come from a brute force written only for this test:
derived nodes and recursive templates from the raw table metadata, shapes by
plain combination loops (test_aggregation_report_postgres), value slots from
each tree's own SEMI edges. Never skipped: start the database with
`docker compose up -d`.
"""

from collections import Counter
from math import comb

import pytest

from brutal_sql.candidates import Caps, plan_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.postgres_fetcher import fetch_schema_tables
from brutal_sql.db.table_metadata import TableMetadata
from brutal_sql.flow import (
    CandidateLimitError,
    estimate_candidates,
    find_all_join_variants,
    generate_aggregation_shapes,
    shape_bound,
)
from brutal_sql.flow.derived_defaults import (
    DERIVED_DEFAULT_CAPS,
    DERIVED_NODE_MAX_AGGS,
    extend_with_derived_nodes,
)
from brutal_sql.flow.derived_report import (
    DerivedCountReport,
    DerivedCountRow,
    count_derived_candidates,
    format_derived_counts,
)
from brutal_sql.flow.prepared_schema import DEFAULT_CAPS
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_derived_brute_force import (
    brute_force_shapes,
    brute_force_value_slots,
)
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph

pytestmark = pytest.mark.postgres

MAX_TABLES, MAX_ATTRS, MAX_GROUPBY, MAX_AGGS, _ = DERIVED_DEFAULT_CAPS


@pytest.fixture(scope="module")
def base(joins_shop_schema: ConnectionSettings) -> Graph:
    """The annotated joins_shop, without derived nodes."""
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def extended(base: Graph) -> Graph:
    """The annotated joins_shop with its derived nodes."""
    return extend_with_derived_nodes(base)


@pytest.fixture(scope="module")
def report(extended: Graph) -> DerivedCountReport:
    return count_derived_candidates(extended, MAX_TABLES, MAX_GROUPBY, MAX_AGGS)


def brute_force_derived_nodes(tables: list[TableMetadata], base: Graph) -> int:
    """Σ C(items, 1..max_aggs) over each one-column, non-self foreign key.

    The items of a table are a COUNT of its one-column primary key plus one
    AGG slot per measure column (its annotated role).
    """
    total = 0
    for table in tables:
        measures = [
            a for a in base.get_node(table.name).attributes if a.role == "measure"
        ]
        items = len(measures) + (len(table.primary_key) == 1)
        for key in table.foreign_keys:
            if len(key.column_names) == 1 and key.referred_table != table.name:
                sizes = range(1, DERIVED_NODE_MAX_AGGS + 1)
                total += sum(comb(items, size) for size in sizes)
    return total


def brute_force_recursive(tables: list[TableMetadata]) -> int:
    """Two templates per foreign key from a table to itself."""
    return 2 * sum(
        1
        for table in tables
        for key in table.foreign_keys
        if key.referred_table == table.name
    )


def brute_force_rows(base: Graph, extended: Graph) -> dict[int, Counter[str]]:
    """Per tree size: derived trees, shapes and value slots, by plain loops.

    A derived tree is one holding a table the base graph does not have.
    """
    added = {node.name for node in extended.nodes} - {n.name for n in base.nodes}
    rows: dict[int, Counter[str]] = {}
    for tree in find_all_join_variants(extended, MAX_TABLES):
        if added.isdisjoint(tree.tables):
            continue
        row = rows.setdefault(len(tree.tables), Counter())
        row["derived_trees"] += 1
        row["shapes"] += brute_force_shapes(extended, tree, MAX_GROUPBY, MAX_AGGS)
        row["value_slots"] += brute_force_value_slots(extended, tree, added)
    return rows


def test_the_report_equals_the_brute_force(
    joins_shop_schema: ConnectionSettings,
    base: Graph,
    extended: Graph,
    report: DerivedCountReport,
) -> None:
    tables = fetch_schema_tables(joins_shop_schema)
    assert report.derived_nodes == brute_force_derived_nodes(tables, base)
    assert report.recursive_templates == brute_force_recursive(tables)
    expected = brute_force_rows(base, extended)
    for row in report.rows:
        want = expected.get(row.tables, Counter())
        got = (row.derived_trees, row.shapes, row.value_slot_variants)
        assert got == (want["derived_trees"], want["shapes"], want["value_slots"])


def test_the_recorded_numbers(report: DerivedCountReport) -> None:
    assert (report.derived_nodes, report.recursive_templates) == (8, 2)
    assert report.rows == RECORDED
    total = format_derived_counts(report).split("\n")[-1]
    assert total.split() == ["All", "2312", "304478", "703", "637862"]


def test_every_tree_estimate_is_at_least_its_real_count(extended: Graph) -> None:
    trees = find_all_join_variants(extended, MAX_TABLES)
    for tree in trees:
        real = len(generate_aggregation_shapes(extended, tree, MAX_GROUPBY, MAX_AGGS))
        assert shape_bound(extended, tree, MAX_GROUPBY, MAX_AGGS) >= real


def test_the_estimate_is_at_least_the_planned_candidates(extended: Graph) -> None:
    planned: Counter[int] = Counter()
    for each in plan_candidates(extended, DERIVED_DEFAULT_CAPS):
        planned[len(each.tree.tables)] += each.plain_count + len(each.shapes)
    estimate = estimate_candidates(extended, MAX_TABLES, MAX_GROUPBY, MAX_AGGS)
    assert all(row.total >= planned[row.tables] for row in estimate)
    assert sum(planned.values()) == 179_274


def test_the_derived_default_caps_keep_joins_shop_under_max_candidates(
    extended: Graph,
) -> None:
    caps = DERIVED_DEFAULT_CAPS
    assert caps.max_candidates == MAX_CANDIDATES
    planned = sum(
        p.plain_count + len(p.shapes) for p in plan_candidates(extended, caps)
    )
    assert 0 < planned <= MAX_CANDIDATES


def test_the_base_default_caps_are_refused_on_the_extended_graph(
    extended: Graph,
) -> None:
    assert DEFAULT_CAPS.max_tables == MAX_TABLES + 1
    with pytest.raises(CandidateLimitError, match="over max_candidates 1,000,000"):
        plan_candidates(extended, DEFAULT_CAPS)


def test_a_cap_one_under_the_planned_count_is_refused(extended: Graph) -> None:
    caps = Caps(MAX_TABLES, MAX_ATTRS, MAX_GROUPBY, MAX_AGGS, 179_273)
    with pytest.raises(CandidateLimitError):
        plan_candidates(extended, caps)


RECORDED = [
    DerivedCountRow(1, 0, 0, 0, 0),
    DerivedCountRow(2, 32, 1144, 8, 1428),
    DerivedCountRow(3, 324, 22818, 91, 40432),
    DerivedCountRow(4, 1956, 280516, 604, 596002),
]
