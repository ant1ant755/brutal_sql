"""Skeleton sentence: one plain sentence for a join tree, walked from its root.

The root is the subject. Each edge, walked away from the root, adds one
phrase built with the join type's template (see ``templates.py``); the
child's whole branch fills the template's ``{child}`` slot. So:

* a chain continues from the last table: "customer placed orders contains
  order items";
* branches from the same table are joined with "and": "orders placed by
  customer and orders received complaints";
* an ANTI or SEMI branch is phrased as one unit with its inner edges:
  "customer not placed orders contains order items";
* a LEFT edge names only its child table, so the verb stays next to it, and
  the child's own branches follow as a clause about the child: "orders, with
  complaints received if any, complaints filed by customer".

Verbs come from the graph edge walked from parent to child, exactly as
annotated. Table names are read with "_" as a space ("order items"). The child
edges of each table are taken in canonical-key order (edge_id, then join
type), so the same tree always gives the same sentence, whatever order it
lists its edges in. The sentence ends with a full stop.

``tree_sentences`` gives an inner-only tree one sentence per entity table,
each walked from that table as its subject; see its docstring.
"""

import logging

from brutal_sql.graph import (
    PLACEHOLDER_VERBS,
    Edge,
    Graph,
    JoinTree,
    JoinType,
    NodeNotFoundError,
    TableType,
    TreeEdge,
    reroot_tree,
)
from brutal_sql.sentences.templates import (
    SentenceTemplateError,
    phrase_join,
    phrase_left_branch,
    phrase_table,
)

BRANCH_SEPARATOR = " and "
"""Joins the phrases of branches that leave the same table."""

FULL_STOP = "."

logger = logging.getLogger(__name__)


class SkeletonSentenceError(SentenceTemplateError):
    """Raised when a join tree cannot be put into a sentence."""


def skeleton_sentence(graph: Graph, tree: JoinTree) -> str:
    """Return the sentence for tree, walked from its root, ending in a full stop.

    graph is the annotated graph the tree was built on; it gives each edge's
    verb. Example: customer ANTI orders gives "customer not placed orders.".
    Raises SkeletonSentenceError if graph or tree has the wrong type, or an
    edge of the tree is missing from graph or has no real verb (a placeholder
    such as "TODO").
    """
    _require_graph_and_tree(graph, tree)
    return _subtree_phrase(graph, tree, tree.root) + FULL_STOP


def tree_sentences(graph: Graph, tree: JoinTree) -> list[str]:
    """Return the sentences for tree: one per subject a question may start from.

    An inner-only tree (every edge INNER) is the same SQL from any root, so it
    gets one sentence per table whose ontology type is entity, each walked
    from that table: the tree's root first if it is an entity, then the
    others by name. customer INNER orders gives ["customer placed orders.",
    "orders placed by customer."]. Dimension tables and tables with no type
    are never the subject. A tree with a LEFT, ANTI or SEMI edge gets one
    sentence, from its own root, since the kept side decides the subject. An
    inner-only tree with no entity table falls back to its own root and logs
    a warning. All sentences describe this one tree and its SQL.
    Raises SkeletonSentenceError as skeleton_sentence does, for any of the
    sentences.
    """
    _require_graph_and_tree(graph, tree)
    if not _is_inner_only(tree):
        return [skeleton_sentence(graph, tree)]
    subjects = _entity_subjects(graph, tree)
    if not subjects:
        logger.warning(
            "join tree rooted at %r has no entity table among %r; "
            "using its own root as the subject",
            tree.root,
            list(tree.tables),
        )
        return [skeleton_sentence(graph, tree)]
    return [_sentence_from(graph, tree, subject) for subject in subjects]


def _require_graph_and_tree(graph: object, tree: object) -> None:
    """Raise SkeletonSentenceError unless graph is a Graph and tree a JoinTree."""
    if not isinstance(graph, Graph):
        raise SkeletonSentenceError(f"not a Graph: {graph!r}")
    if not isinstance(tree, JoinTree):
        raise SkeletonSentenceError(f"not a JoinTree: {tree!r}")


def _is_inner_only(tree: JoinTree) -> bool:
    """True when every edge of tree is an INNER join (or it has no edges)."""
    return all(edge.join_type is JoinType.INNER for edge in tree.edges)


def _entity_subjects(graph: Graph, tree: JoinTree) -> list[str]:
    """Return the entity tables of tree: the root first, then the rest by name."""
    others = sorted(table for table in tree.tables if table != tree.root)
    return [
        table
        for table in [tree.root, *others]
        if graph.get_node(table).table_type is TableType.ENTITY
    ]


def _sentence_from(graph: Graph, tree: JoinTree, subject: str) -> str:
    """Return the sentence for tree walked from subject, one of its tables."""
    if subject == tree.root:
        return skeleton_sentence(graph, tree)
    return skeleton_sentence(graph, reroot_tree(graph, tree, subject))


def _subtree_phrase(graph: Graph, tree: JoinTree, table: str) -> str:
    """Return the phrase for table and every branch below it."""
    children = _child_edges(tree, table)
    if not children:
        return phrase_table(_readable_name(table))
    branches = [_edge_phrase(graph, tree, edge) for edge in children]
    return BRANCH_SEPARATOR.join(branches)


def _edge_phrase(graph: Graph, tree: JoinTree, edge: TreeEdge) -> str:
    """Return the phrase for one edge and the child's branches below it.

    A LEFT edge names only its child table, so its verb stays next to that
    table; the child's own branches follow as a clause about the child.
    """
    parent = _readable_name(edge.parent_table)
    verb = _verb_for(graph, edge)
    below = _subtree_phrase(graph, tree, edge.child_table)
    if edge.join_type is JoinType.LEFT and _child_edges(tree, edge.child_table):
        child = _readable_name(edge.child_table)
        return phrase_left_branch(parent, verb, child, below)
    return phrase_join(edge.join_type, parent, verb, below)


def _child_edges(tree: JoinTree, table: str) -> list[TreeEdge]:
    """Return the edges leaving table, sorted by edge_id then join type."""
    leaving = [edge for edge in tree.edges if edge.parent_table == table]
    return sorted(leaving, key=lambda edge: (edge.edge_id, edge.join_type.value))


def _verb_for(graph: Graph, tree_edge: TreeEdge) -> str:
    """Return the verb of the graph edge walked from parent to child.

    Raises SkeletonSentenceError if that verb is still a placeholder.
    """
    edge = _graph_edge_for(graph, tree_edge)
    if edge.verb_label.strip() in PLACEHOLDER_VERBS:
        raise SkeletonSentenceError(
            f"{_describe(tree_edge)} has no verb, only the placeholder "
            f"{edge.verb_label!r}; annotate it first"
        )
    return edge.verb_label


def _graph_edge_for(graph: Graph, tree_edge: TreeEdge) -> Edge:
    """Return the graph edge with the tree edge's edge_id, parent and child.

    Raises SkeletonSentenceError if the graph has no such edge.
    """
    try:
        parent = graph.get_node(tree_edge.parent_table)
    except NodeNotFoundError as error:
        raise SkeletonSentenceError(
            f"{_describe(tree_edge)} is not in the graph, so it has no verb"
        ) from error
    wanted = (tree_edge.edge_id, tree_edge.child_table)
    for edge in parent.edges:
        if (edge.edge_id, edge.target_table) == wanted:
            return edge
    raise SkeletonSentenceError(
        f"{_describe(tree_edge)} is not in the graph, so it has no verb"
    )


def _describe(tree_edge: TreeEdge) -> str:
    """Name a tree edge by its edge_id and its parent and child tables."""
    return (
        f"edge {tree_edge.edge_id!r} "
        f"({tree_edge.parent_table} -> {tree_edge.child_table})"
    )


def _readable_name(table: str) -> str:
    """Return the table name as words: order_items -> "order items"."""
    return table.replace("_", " ")
