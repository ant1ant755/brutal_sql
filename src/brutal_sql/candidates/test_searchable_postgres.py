"""The searchable build on joins_shop: derived slots, value slots, recursion.

ANT-117: build_candidates(..., searchable=True) over the annotated joins_shop
extended with its derived nodes, at DERIVED_DEFAULT_CAPS (4 tables, 2/2/2).
It keeps the trees whose summaries have AGG slots, adds a candidate per
value-slot variant and operator ("more than N orders") and the two recursive
candidates of employee -> managers. The default build of the same graph is
unchanged (CANDIDATE_COUNT in test_derived_collisions_postgres.py). Never
skipped: start the database with `docker compose up -d`.
"""

from collections import Counter

import pytest
from sqlalchemy import Connection

from brutal_sql.candidates import (
    Candidate,
    build_candidates,
    check_candidates,
    describe_check,
    fill_candidate,
)
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.derived_defaults import (
    DERIVED_DEFAULT_CAPS,
    extend_with_derived_nodes,
)
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

SEARCHABLE_COUNT = 260_111
DEFAULT_COUNT = 179_274
MORE_THAN_N_ORDERS = "customer with number of orders greater than ___."


@pytest.fixture(scope="module")
def extended(joins_shop_schema: ConnectionSettings) -> Graph:
    """The annotated joins_shop with its derived nodes."""
    return extend_with_derived_nodes(annotated_shop(joins_shop_schema))


@pytest.fixture(scope="module")
def searchable(extended: Graph) -> list[Candidate]:
    """Every searchable candidate of the extended joins_shop."""
    return build_candidates(extended, *DERIVED_DEFAULT_CAPS, searchable=True)


@pytest.fixture
def shop(joins_shop_schema: ConnectionSettings) -> Connection:
    """A connection to joins_shop."""
    with open_connection(joins_shop_schema) as connection:
        yield connection


def kinds(candidates: list[Candidate]) -> Counter:
    """Count the candidates by kind."""
    return Counter(kind_of(candidate) for candidate in candidates)


def kind_of(candidate: Candidate) -> str:
    """recursive, value slot, aggregation or plain."""
    if candidate.tree_key.startswith("recursive/"):
        return "recursive"
    if candidate.value_slots:
        return "value slot"
    return "aggregation" if candidate.is_aggregation else "plain"


def test_searchable_build_has_no_collisions(searchable: list[Candidate]) -> None:
    check = check_candidates(searchable)
    assert check.collision_count == 0, describe_check(check, examples=20)
    assert check.duplicates_dropped == 0
    assert len(check.candidates) == SEARCHABLE_COUNT, kinds(searchable)


def test_searchable_adds_to_the_default_count(searchable: list[Candidate]) -> None:
    assert len(searchable) > DEFAULT_COUNT
    assert kinds(searchable)["recursive"] == 2
    assert [kind_of(c) for c in searchable[-2:]] == ["recursive", "recursive"]


def test_more_than_n_orders_is_a_candidate(searchable: list[Candidate]) -> None:
    found = [c for c in searchable if c.sentence == MORE_THAN_N_ORDERS]
    assert len(found) == 1
    (candidate,) = found
    assert candidate.slots == ("value1",)
    assert candidate.value_slots[0].operators == (">",)


def test_more_than_n_orders_runs_with_a_bound_value(
    searchable: list[Candidate], shop: Connection
) -> None:
    (candidate,) = [c for c in searchable if c.sentence == MORE_THAN_N_ORDERS]
    filled = fill_candidate(candidate, values={"value1": 1})
    assert "%(value1)s" in filled.sql and filled.parameters == {"value1": 1}
    rows = shop.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    assert {row[0] for row in rows} == {1}


def test_recursive_candidate_runs_with_a_bound_key(
    searchable: list[Candidate], shop: Connection
) -> None:
    below = [c for c in searchable if c.candidate_id.endswith("/below")]
    assert len(below) == 1
    filled = fill_candidate(below[0], values={"value1": 1})
    rows = shop.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    assert sorted(row[0] for row in rows) == [2, 3]


def test_two_slotted_summaries_get_distinct_slot_names(
    searchable: list[Candidate],
) -> None:
    for candidate in searchable:
        markers = SLOT_PATTERN.findall(candidate.sql_template)
        assert len(markers) == len(set(markers)), candidate.candidate_id
    assert any(
        sum(slot.startswith("agg") for slot in c.slots) >= 2 and not c.is_aggregation
        for c in searchable
    )


def test_every_slotted_kind_runs_once_filled(
    searchable: list[Candidate], shop: Connection
) -> None:
    for kind in ("plain", "aggregation", "value slot"):
        candidate = next(
            c
            for c in searchable
            if kind_of(c) == kind and any(s.startswith("agg") for s in c.slots)
        )
        functions = {s: "SUM" for s in candidate.slots if s.startswith("agg")}
        values = {s: 0 for s in candidate.slots if s.startswith("value")}
        filled = fill_candidate(candidate, functions, values)
        shop.exec_driver_sql(filled.sql + " LIMIT 1", filled.parameters).fetchall()
