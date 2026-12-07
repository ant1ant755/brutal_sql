"""Tests for mirror names and role names in skeleton sentences (ANT-67)."""

from typing import Any

import pytest

from brutal_sql.graph import (
    EntityAttribute,
    EntityNode,
    Graph,
    JoinTree,
    JoinType,
    MirrorSource,
    TreeEdge,
    apply_annotations,
    draft_annotations,
)
from brutal_sql.graph.test_annotations_draft import make_orders_graph
from brutal_sql.sentences import (
    SkeletonSentenceError,
    skeleton_sentence,
    tree_sentences,
)

MANAGER_KEY = "employee_manager_id_fkey"
BILLING = "orders_billing_fkey"
SHIPPING = "orders_shipping_fkey"
CUSTOMER = "orders_customer_fkey"
TYPES = {"customer": "entity", "address": "dimension", "orders": "entity"}
DISTINCT_VERBS = {
    CUSTOMER: ("placed by", "placed", None),
    BILLING: ("billed to", "billed for", "billing"),
    SHIPPING: ("shipped to", "shipped for", "shipping"),
}


def make_staff_graph() -> Graph:
    """employee.manager_id -> managers.id, managers mirroring employee."""
    employee = EntityNode(
        "employee", [EntityAttribute(name, name) for name in ("id", "manager_id")]
    )
    managers = EntityNode(
        "managers",
        [EntityAttribute("id", "id")],
        mirror_of=MirrorSource("employee", "manager_id", "id", (("id", "id"),)),
    )
    graph = Graph("staff", [employee, managers])
    graph.add_foreign_key(
        "employee",
        "manager_id",
        "managers",
        "id",
        "reported to",
        "managed",
        edge_id=MANAGER_KEY,
        nullable=True,
    )
    return graph


def annotated_orders(verbs: dict[str, tuple[str, str, str | None]]) -> Graph:
    """The orders graph (customer, two keys to address) with verbs and roles."""
    annotations: dict[str, Any] = draft_annotations(make_orders_graph())
    for table, table_type in TYPES.items():
        annotations["tables"][table]["type"] = table_type
    for edge_id, (forward, backward, role_name) in {**DISTINCT_VERBS, **verbs}.items():
        annotations["edges"][edge_id].update(
            verb_forward=forward, verb_backward=backward, role_name=role_name
        )
    return apply_annotations(make_orders_graph(), annotations)


def same_verb(billing_role: str | None, shipping_role: str | None) -> Graph:
    """Billing and shipping both read "has" / "used by", with the given roles."""
    return annotated_orders(
        {
            BILLING: ("has", "used by", billing_role),
            SHIPPING: ("has", "used by", shipping_role),
        }
    )


def tree(graph: Graph, root: str, edges: list[TreeEdge]) -> JoinTree:
    tables = (root, *(edge.child_table for edge in edges))
    return JoinTree(root, tables, tuple(edges), graph=graph)


def sentence(graph: Graph, root: str, edges: list[TreeEdge]) -> str:
    return skeleton_sentence(graph, tree(graph, root, edges))


STAFF = make_staff_graph()


def test_dod_mirror_is_read_by_its_own_name() -> None:
    edge = TreeEdge(MANAGER_KEY, "employee", "managers")
    assert sentence(STAFF, "employee", [edge]) == "employee reported to managers."


def test_mirror_as_root_is_read_by_its_own_name() -> None:
    edge = TreeEdge(MANAGER_KEY, "managers", "employee")
    assert sentence(STAFF, "managers", [edge]) == "managers managed employee."


def test_mirror_alone_is_read_by_its_own_name() -> None:
    assert sentence(STAFF, "managers", []) == "managers."


def test_mirror_under_semi_keeps_its_own_name() -> None:
    edge = TreeEdge(MANAGER_KEY, "employee", "managers", JoinType.SEMI, True)
    assert sentence(STAFF, "employee", [edge]) == ("employee who reported to managers.")


def test_physical_name_never_stands_for_the_mirror() -> None:
    edge = TreeEdge(MANAGER_KEY, "employee", "managers")
    sentences = tree_sentences(STAFF, tree(STAFF, "employee", [edge]))
    assert sentences == ["employee reported to managers."]
    assert all(text.count("employee") == 1 for text in sentences)


def test_dod_billing_and_shipping_trees_give_different_sentences() -> None:
    graph = annotated_orders({})
    billing = sentence(graph, "orders", [TreeEdge(BILLING, "orders", "address")])
    shipping = sentence(graph, "orders", [TreeEdge(SHIPPING, "orders", "address")])
    assert billing == "orders billed to address."
    assert shipping == "orders shipped to address."


def test_shared_verb_puts_the_role_name_before_the_child() -> None:
    graph = same_verb("billing", "shipping")
    billing = sentence(graph, "orders", [TreeEdge(BILLING, "orders", "address")])
    shipping = sentence(graph, "orders", [TreeEdge(SHIPPING, "orders", "address")])
    assert billing == "orders has billing address."
    assert shipping == "orders has shipping address."


def test_shared_backward_verb_puts_the_role_name_before_the_child() -> None:
    graph = same_verb("billing", "shipping")
    edge = TreeEdge(SHIPPING, "address", "orders")
    assert sentence(graph, "address", [edge]) == ("address used by shipping orders.")


def test_role_qualified_child_continues_the_chain() -> None:
    graph = same_verb("billing", "shipping")
    edges = [
        TreeEdge(BILLING, "address", "orders"),
        TreeEdge(CUSTOMER, "orders", "customer"),
    ]
    assert sentence(graph, "address", edges) == (
        "address used by billing orders placed by customer."
    )


def test_role_qualified_child_of_a_left_branch() -> None:
    graph = same_verb("billing", "shipping")
    edges = [
        TreeEdge(BILLING, "address", "orders", JoinType.LEFT, True),
        TreeEdge(CUSTOMER, "orders", "customer"),
    ]
    assert sentence(graph, "address", edges) == (
        "address, with billing orders used by if any, "
        "billing orders placed by customer."
    )


def test_role_name_is_left_out_when_the_verbs_differ() -> None:
    graph = annotated_orders({})
    edge = TreeEdge(BILLING, "address", "orders")
    assert sentence(graph, "address", [edge]) == "address billed for orders."


def test_edge_without_parallel_keys_ignores_its_role_name() -> None:
    graph = annotated_orders({CUSTOMER: ("placed by", "placed", "buyer")})
    edge = TreeEdge(CUSTOMER, "orders", "customer")
    assert sentence(graph, "orders", [edge]) == "orders placed by customer."


@pytest.mark.parametrize(
    "billing_role, shipping_role",
    [(None, None), ("billing", None), (None, "shipping"), ("same", "same")],
)
def test_shared_verb_without_distinct_roles_raises(
    billing_role: str | None, shipping_role: str | None
) -> None:
    graph = same_verb(billing_role, shipping_role)
    edge = TreeEdge(SHIPPING, "orders", "address")
    with pytest.raises(SkeletonSentenceError) as raised:
        sentence(graph, "orders", [edge])
    message = str(raised.value)
    assert f"['{BILLING}', '{SHIPPING}']" in message
    assert "role name" in message


def test_shared_backward_verb_without_roles_raises() -> None:
    graph = same_verb(None, None)
    edge = TreeEdge(BILLING, "address", "orders")
    with pytest.raises(SkeletonSentenceError, match=BILLING):
        sentence(graph, "address", [edge])


def test_shared_verb_ignores_outer_spaces() -> None:
    graph = annotated_orders(
        {BILLING: ("has", "used by", None), SHIPPING: (" has ", "used by", None)}
    )
    edge = TreeEdge(BILLING, "orders", "address")
    with pytest.raises(SkeletonSentenceError, match=SHIPPING):
        sentence(graph, "orders", [edge])
