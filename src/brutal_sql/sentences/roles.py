"""Readable names for the child table of a tree edge: mirrors and role names.

A mirror node (e.g. ``managers``, a copy of ``employee``) is read by its own
name, never by its physical table.

Two foreign keys between the same two tables (e.g. ``orders.billing_address_id``
and ``orders.shipping_address_id`` to ``address``) give *parallel* edges: edges
from the same parent node to the same child node in the same direction (both
forward or both backward), as the ontology validator groups them. Two foreign
keys pointing at each other (dept.head_id -> person, person.dept_id -> dept)
are not parallel. When parallel edges have
different verbs ("billed to", "shipped to"), the verbs already tell them apart
and the child is read by its name. When they share a verb, the child is read
with the edge's role name in front ("billing address", "shipping address").
If the role names are then missing or the same, the sentences would be equal
for different SQL, so SkeletonSentenceError is raised naming the edge_ids.
"""

from brutal_sql.graph import Edge, Graph, TreeEdge
from brutal_sql.sentences.errors import SkeletonSentenceError


def readable_name(name: str) -> str:
    """Return a table or role name as words: order_items -> "order items".

    Raises SkeletonSentenceError when name is not a non-blank string.
    """
    if not isinstance(name, str) or not name.strip():
        raise SkeletonSentenceError(f"name must be a non-blank string, got {name!r}")
    return name.replace("_", " ")


def child_name(graph: Graph, tree_edge: TreeEdge, edge: Edge) -> str:
    """Return the words for the child table of tree_edge, walked along edge.

    edge is the graph edge for tree_edge. The child is read by its own node
    name, with edge's role name in front when a parallel edge shares its verb.
    Raises SkeletonSentenceError when such parallel edges lack distinct role
    names.
    """
    name = readable_name(tree_edge.child_table)
    clashing = _same_verb_parallels(graph, tree_edge, edge)
    if not clashing:
        return name
    _require_distinct_roles(tree_edge, edge, clashing)
    return f"{readable_name(str(edge.role_name))} {name}"


def _same_verb_parallels(graph: Graph, tree_edge: TreeEdge, edge: Edge) -> list[Edge]:
    """Return the other parent -> child edges in edge's direction with its verb."""
    verb = edge.verb_label.strip()
    return [
        other
        for other in graph.get_node(tree_edge.parent_table).edges
        if other.target_table == tree_edge.child_table
        and other.edge_type == edge.edge_type
        and other.edge_id != edge.edge_id
        and other.verb_label.strip() == verb
    ]


def _require_distinct_roles(
    tree_edge: TreeEdge, edge: Edge, clashing: list[Edge]
) -> None:
    """Raise SkeletonSentenceError unless edge and clashing have distinct roles.

    The message names every edge_id, then each edge with no role name and each
    role name used twice.
    """
    edges = [edge, *clashing]
    problems = _role_problems(edges)
    if not problems:
        return
    edge_ids = sorted(str(each.edge_id) for each in edges)
    raise SkeletonSentenceError(
        f"edges {edge_ids!r} ({tree_edge.parent_table} -> "
        f"{tree_edge.child_table}) share the verb {edge.verb_label.strip()!r} "
        f"and need distinct role names ({'; '.join(problems)}); set role_name "
        "for each in the annotations file"
    )


def _role_problems(edges: list[Edge]) -> list[str]:
    """Describe each edge without a role name and each repeated role name."""
    missing = sorted(str(each.edge_id) for each in edges if each.role_name is None)
    problems = [f"edge {edge_id!r} has no role name" for edge_id in missing]
    roles = [each.role_name for each in edges if each.role_name is not None]
    for role_name in sorted({role for role in roles if roles.count(role) > 1}):
        problems.append(f"role name {role_name!r} is used more than once")
    return problems
