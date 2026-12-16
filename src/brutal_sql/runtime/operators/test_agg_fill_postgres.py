"""Definition of done for ANT-97: AGG fill on joins_shop candidates.

Never skipped: start the database with `docker compose up -d`.
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import AggFillOperator

pytestmark = pytest.mark.postgres

INNER_TREE = "customer+orders[orders_customer_id_fkey:inner:]"


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def by_country(graph: Graph) -> Candidate:
    candidates = build_candidates(graph, 2, 1, 1, 1)
    return next(
        c
        for c in candidates
        if c.tree_key == INNER_TREE and c.output_columns == ("customer.country", "agg1")
    )


@pytest.fixture(scope="module")
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def run(connection: Connection, candidate: Candidate) -> dict[str, Decimal]:
    """Run a filled candidate and return its rows as {country: value}."""
    filled = fill_candidate(candidate)
    rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    return {row[0]: row[1] for row in rows}


def test_total_amount_per_country_runs_sum_on_joins_shop(
    graph: Graph, by_country: Candidate, connection: Connection
) -> None:
    question = {"question": "total amount per country"}
    filled = AggFillOperator(graph).apply(by_country, question)
    assert filled.sentence == (
        "customer placed orders, total of total amount, by country."
    )
    assert run(connection, filled) == {"UK": Decimal("14.50"), "DE": Decimal("0.00")}


def test_which_customer_spent_the_most_fills_sum_on_joins_shop(
    graph: Graph, by_country: Candidate, connection: Connection
) -> None:
    question = {"question": "which country spent the most"}
    (filled, version), _ = AggFillOperator(graph).apply_all(by_country, question)
    assert dict(version.order_hints[0].parameters)["sort_column"] == "agg1"
    assert run(connection, filled)["UK"] == Decimal("14.50")


def test_four_unhinted_versions_all_run_on_joins_shop(
    graph: Graph, by_country: Candidate, connection: Connection
) -> None:
    built = AggFillOperator(graph).apply_all(by_country, {"question": "by country"})
    results = {version.variant: run(connection, c)["UK"] for c, version in built}
    assert results == {
        "sum": Decimal("14.50"),
        "avg": Decimal("7.25"),
        "min": Decimal("7.00"),
        "max": Decimal("7.50"),
    }


def test_which_customer_spent_the_most_on_a_customer_grouped_candidate(
    graph: Graph, connection: Connection
) -> None:
    by_customer = next(
        c
        for c in build_candidates(graph, 2, 1, 1, 1)
        if c.output_columns == ("orders.customer_id", "agg1")
        and 'SUM("orders"."total_amount")' in c.sql_template.replace("{agg1}", "SUM")
    )
    question = {"question": "which customer spent the most"}
    built = AggFillOperator(graph).apply_all(by_customer, question)
    assert [version.variant for _, version in built] == ["sum", "max"]
    (order,) = built[0][1].order_hints
    assert dict(order.parameters) == {
        "direction": "DESC",
        "n": 1,
        "sort_column": "agg1",
    }
    assert run(connection, built[0][0]) == {1: Decimal("14.50"), 3: Decimal("0.00")}
