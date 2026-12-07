"""Two foreign keys pointing at each other are not parallel edges (ANT-67)."""

from brutal_sql.graph import (
    EntityAttribute,
    EntityNode,
    Graph,
    JoinTree,
    TreeEdge,
    find_ontology_problems,
)
from brutal_sql.sentences import skeleton_sentence

HEAD_KEY = "dept_head_fkey"
DEPT_KEY = "person_dept_fkey"


def make_circular_graph(person_backward_verb: str) -> Graph:
    """dept.head_id -> person ("has"), person.dept_id -> dept, both entities."""
    dept = EntityNode(
        "dept", [EntityAttribute("id", "id"), EntityAttribute("head_id", "head_id")]
    )
    person = EntityNode(
        "person", [EntityAttribute("id", "id"), EntityAttribute("dept_id", "dept_id")]
    )
    graph = Graph("org", [dept, person])
    graph.add_foreign_key(
        "dept", "head_id", "person", "id", "has", "heads", edge_id=HEAD_KEY
    )
    graph.add_foreign_key(
        "person",
        "dept_id",
        "dept",
        "id",
        "works in",
        person_backward_verb,
        edge_id=DEPT_KEY,
    )
    return graph


def dept_to_person(graph: Graph, edge_id: str) -> str:
    edge = TreeEdge(edge_id, "dept", "person")
    return skeleton_sentence(
        graph, JoinTree("dept", ("dept", "person"), (edge,), graph=graph)
    )


def test_circular_keys_with_one_verb_need_no_role_names() -> None:
    graph = make_circular_graph("has")
    assert dept_to_person(graph, HEAD_KEY) == "dept has person."
    assert dept_to_person(graph, DEPT_KEY) == "dept has person."


def test_validator_also_asks_no_role_names_for_circular_keys() -> None:
    problems = find_ontology_problems(make_circular_graph("has"))
    assert not [problem for problem in problems if "role name" in problem]


def test_circular_keys_with_different_verbs_read_as_annotated() -> None:
    graph = make_circular_graph("employs")
    assert dept_to_person(graph, DEPT_KEY) == "dept employs person."
