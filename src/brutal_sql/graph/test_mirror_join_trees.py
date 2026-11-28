"""Tests for join trees through a mirror table (self-join), no database."""

import pytest

from brutal_sql.graph import (
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    JoinTree,
    JoinTreeError,
    MirrorSource,
    NodeNotFoundError,
    TreeEdge,
    find_spanning_trees,
    physical_table_for,
)

MANAGER_KEY = "employee_manager_id_fkey"


def make_staff_graph() -> Graph:
    """employee.manager_id -> managers.id, managers mirroring employee."""
    employee = EntityNode(
        "employee",
        [EntityAttribute(name, name) for name in ("id", "manager_id", "name")],
    )
    source = MirrorSource(
        "employee", "manager_id", "id", (("id", "id"), ("name", "name"))
    )
    managers = EntityNode(
        "managers",
        [EntityAttribute("id", "id"), EntityAttribute("name", "name")],
        mirror_of=source,
    )
    graph = Graph("staff", [employee, managers])
    graph.add_foreign_key(
        "employee",
        "manager_id",
        "managers",
        "id",
        "reports to",
        "manages",
        edge_id=MANAGER_KEY,
        nullable=True,
    )
    return graph


def test_self_join_gives_one_tree_through_the_mirror() -> None:
    trees = find_spanning_trees(make_staff_graph(), ["employee", "managers"])
    assert len(trees) == 1
    edge = trees[0].edges[0]
    assert (edge.edge_id, edge.parent_table, edge.child_table) == (
        MANAGER_KEY,
        "employee",
        "managers",
    )


def test_mirror_can_be_the_root() -> None:
    edge = TreeEdge(MANAGER_KEY, "managers", "employee")
    tree = JoinTree(
        "managers", ("managers", "employee"), (edge,), graph=make_staff_graph()
    )
    assert tree.root == "managers"


def test_one_table_tree_of_the_mirror_is_valid() -> None:
    tree = JoinTree("managers", ("managers",), (), graph=make_staff_graph())
    assert tree.edges == ()


def test_physical_table_of_the_mirror_is_employee() -> None:
    assert physical_table_for(make_staff_graph(), "managers") == "employee"


def test_physical_table_of_an_ordinary_table_is_itself() -> None:
    assert physical_table_for(make_staff_graph(), "employee") == "employee"


def test_physical_table_of_an_unknown_table_raises() -> None:
    with pytest.raises(NodeNotFoundError):
        physical_table_for(make_staff_graph(), "contractors")


def test_mirror_without_its_physical_table_raises_in_a_tree() -> None:
    graph = make_staff_graph()
    graph.remove_node("employee")
    with pytest.raises(JoinTreeError, match="stands for 'employee'"):
        JoinTree("managers", ("managers",), (), graph=graph)
    with pytest.raises(JoinTreeError, match="not in the graph"):
        physical_table_for(graph, "managers")


def test_mirror_source_without_physical_table_is_rejected() -> None:
    with pytest.raises(GraphError, match="physical_table"):
        MirrorSource("", "manager_id", "id", (("id", "id"),))
