"""The graph edge behind a tree edge, and its verb, for the sentence builders."""

from brutal_sql.graph import (
    PLACEHOLDER_VERBS,
    Edge,
    Graph,
    NodeNotFoundError,
    TreeEdge,
)
from brutal_sql.sentences.errors import SkeletonSentenceError


def graph_edge_for(graph: Graph, tree_edge: TreeEdge) -> Edge:
    """Return the graph edge with the tree edge's edge_id, parent and child.

    Raises SkeletonSentenceError if the graph has no such edge.
    """
    try:
        parent = graph.get_node(tree_edge.parent_table)
    except NodeNotFoundError as error:
        raise SkeletonSentenceError(
            f"{describe(tree_edge)} is not in the graph, so it has no verb"
        ) from error
    wanted = (tree_edge.edge_id, tree_edge.child_table)
    for edge in parent.edges:
        if (edge.edge_id, edge.target_table) == wanted:
            return edge
    raise SkeletonSentenceError(
        f"{describe(tree_edge)} is not in the graph, so it has no verb"
    )


def real_verb(tree_edge: TreeEdge, edge: Edge) -> str:
    """Return the verb of edge, the graph edge walked for tree_edge.

    Raises SkeletonSentenceError if that verb is still a placeholder.
    """
    if edge.verb_label.strip() in PLACEHOLDER_VERBS:
        raise SkeletonSentenceError(
            f"{describe(tree_edge)} has no verb, only the placeholder "
            f"{edge.verb_label!r}; annotate it first"
        )
    return edge.verb_label


def describe(tree_edge: TreeEdge) -> str:
    """Name a tree edge by its edge_id and its parent and child tables."""
    return (
        f"edge {tree_edge.edge_id!r} "
        f"({tree_edge.parent_table} -> {tree_edge.child_table})"
    )
