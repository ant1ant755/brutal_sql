"""Definition of done for ANT-67 on the real billing schema (two keys to address).

Never skipped: start the database with `docker compose up -d`.
"""

from typing import Any

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.annotated_graph import build_annotated_graph
from brutal_sql.flow.fetch_schema_graph import fetch_schema_graph
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import (
    Graph,
    JoinTree,
    TreeEdge,
    apply_annotations,
    draft_annotations,
)
from brutal_sql.sentences import SkeletonSentenceError, skeleton_sentence

pytestmark = pytest.mark.postgres

BILLING = "orders_billing_fkey"
SHIPPING = "orders_shipping_fkey"
TYPES = {"address": "dimension", "orders": "entity", "complaints": "entity"}


Verbs = dict[str, tuple[str, str, str | None]]


def billing_annotations(graph: Graph, verbs: Verbs) -> dict[str, Any]:
    """Annotations for the billing schema; verbs gives (forward, backward, role)."""
    annotations: dict[str, Any] = draft_annotations(graph)
    for table, table_type in TYPES.items():
        annotations["tables"][table]["type"] = table_type
    for edge_id, entry in annotations["edges"].items():
        forward, backward, role_name = verbs.get(edge_id, ("about", "got", None))
        entry.update(verb_forward=forward, verb_backward=backward, role_name=role_name)
    return annotations


def annotated_billing(settings: ConnectionSettings, verbs: Verbs) -> Graph:
    """Return the billing schema annotated with verbs, ontology validated."""
    annotations = billing_annotations(fetch_schema_graph(settings), verbs)
    return build_annotated_graph(settings, annotations)


def orders_to_address(graph: Graph, edge_id: str) -> str:
    edge = TreeEdge(edge_id, "orders", "address")
    tree = JoinTree("orders", ("orders", "address"), (edge,), graph=graph)
    return skeleton_sentence(graph, tree)


def test_dod_billing_and_shipping_give_two_sentences(
    billing_schema: ConnectionSettings,
) -> None:
    graph = annotated_billing(
        billing_schema,
        {
            BILLING: ("billed to", "billed for", "billing"),
            SHIPPING: ("shipped to", "shipped for", "shipping"),
        },
    )
    assert orders_to_address(graph, BILLING) == "orders billed to address."
    assert orders_to_address(graph, SHIPPING) == "orders shipped to address."


def test_shared_verb_uses_the_role_names(billing_schema: ConnectionSettings) -> None:
    graph = annotated_billing(
        billing_schema,
        {
            BILLING: ("has", "used by", "billing"),
            SHIPPING: ("has", "used by", "shipping"),
        },
    )
    assert orders_to_address(graph, BILLING) == "orders has billing address."
    assert orders_to_address(graph, SHIPPING) == "orders has shipping address."


def test_shared_verb_without_role_names_raises(
    billing_schema: ConnectionSettings,
) -> None:
    fetched = fetch_schema_graph(billing_schema)
    verbs: Verbs = {
        BILLING: ("has", "used by", None),
        SHIPPING: ("has", "used by", None),
    }
    graph = apply_annotations(fetched, billing_annotations(fetched, verbs))
    with pytest.raises(SkeletonSentenceError) as raised:
        orders_to_address(graph, BILLING)
    message = str(raised.value)
    assert BILLING in message and SHIPPING in message


def test_mirror_built_from_the_schema_is_read_by_its_own_name(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = annotated_shop(joins_shop_schema)
    edge = TreeEdge("employee_manager_id_fkey", "employee", "managers")
    tree = JoinTree("employee", ("employee", "managers"), (edge,), graph=graph)
    assert skeleton_sentence(graph, tree) == "employee reports to managers."
