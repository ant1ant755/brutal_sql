"""Postgres tests for load_join_graph (the "Join trees" page's data).

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.join_tree_view import load_join_graph
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE

pytestmark = pytest.mark.postgres


def test_leaving_out_employee_also_drops_the_managers_mirror(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = load_join_graph(joins_shop_schema, ANNOTATIONS_FILE, ["employee"])
    assert sorted(node.name for node in graph.nodes) == [
        "complaints",
        "customer",
        "order_items",
        "orders",
        "products",
    ]


def test_no_annotations_file_gives_the_ontology_errors(
    joins_shop_schema: ConnectionSettings,
) -> None:
    with pytest.raises(ProcessingError, match="ontology .* is not ready") as raised:
        load_join_graph(joins_shop_schema, None)
    message = str(raised.value)
    assert "has no table type" in message and "has no forward verb" in message
