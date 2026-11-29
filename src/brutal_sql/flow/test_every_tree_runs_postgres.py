"""Definition of done for ANT-44: every generated join tree runs on Postgres.

Builds the SQL of every distinct tree of the annotated joins_shop graph
(ANT-43), the employee self-join included, and runs each with LIMIT 1. A
failure names the tree's canonical key and its SQL, with any credentials in
the driver's message masked. Never skipped: start the database with
`docker compose up -d`.
"""

from dataclasses import replace

import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from brutal_sql.db import mask_credentials
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import SanitizedDriverError
from brutal_sql.flow import find_all_join_variants
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import (
    EntityAttribute,
    Graph,
    JoinTree,
    canonical_key,
    find_spanning_trees,
)
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

SELF_JOIN = {"employee", "managers"}


class TreeRunError(AssertionError):
    """Raised when a generated join tree's SQL does not run."""


def run_join_tree(
    connection: Connection,
    settings: ConnectionSettings,
    graph: Graph,
    tree: JoinTree,
) -> None:
    """Run the tree's SQL with LIMIT 1 inside a savepoint.

    Raises TreeRunError naming the tree's canonical key and its SQL if
    Postgres rejects it. The driver's message has credentials masked, and the
    raw driver error is not chained (a SanitizedDriverError stands in), so a
    traceback never prints it.
    """
    sql = build_join_sql(graph, tree) + "\nLIMIT 1"
    try:
        with connection.begin_nested():
            connection.exec_driver_sql(sql).fetchall()
    except DBAPIError as error:
        reason = mask_credentials(str(error.orig), settings)
        cause = SanitizedDriverError(f"{type(error).__name__}: {reason}")
        raise TreeRunError(
            f"join tree {canonical_key(tree)} failed: {reason}\n{sql}"
        ) from cause


def test_every_tree_runs_with_no_errors(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = annotated_shop(joins_shop_schema)
    trees = find_all_join_variants(graph, 5)
    self_join = [tree for tree in trees if set(tree.tables) == SELF_JOIN]
    shop = [tree for tree in trees if not set(tree.tables) & SELF_JOIN]
    single = [tree for tree in trees if tree.tables in (("employee",), ("managers",))]
    assert (len(shop), len(self_join), len(single), len(trees)) == (316, 4, 2, 322)
    for tree in trees:
        run_join_tree(shop_connection, joins_shop_schema, graph, tree)


def test_a_broken_tree_is_named_in_the_error(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = annotated_shop(joins_shop_schema)
    customer = graph.get_node("customer")
    wrong_column = EntityAttribute("no_such_column", "no such column")
    broken = replace(customer, attributes=[*customer.attributes, wrong_column])
    graph = Graph(
        graph.schema_name,
        [broken if node.name == "customer" else node for node in graph.nodes],
    )
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    with pytest.raises(TreeRunError) as raised:
        run_join_tree(shop_connection, joins_shop_schema, graph, tree)
    message = str(raised.value)
    assert isinstance(raised.value.__cause__, SanitizedDriverError)
    assert str(canonical_key(tree)) in message
    assert "no_such_column" in message and "LIMIT 1" in message
    # The savepoint rolled back, so the connection still runs the next tree.
    orders_only = find_spanning_trees(graph, ["orders"])[0]
    run_join_tree(shop_connection, joins_shop_schema, graph, orders_only)
