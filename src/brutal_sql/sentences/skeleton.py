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

A mirror table is read by its own name ("managers", not "employee"). A child
reached by one of two foreign keys that share a verb is read with the edge's
role name in front ("billing address"); see ``roles.py``.

``tree_sentences`` gives an inner-only tree one sentence per entity table,
each walked from that table as its subject; see its docstring.
"""

import logging

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinType,
    TableType,
    TreeEdge,
    derived_key_target,
    reroot_tree,
)
from brutal_sql.sentences.derived import (
    SlotPhrase,
    derived_edge_phrase,
    is_derived_table,
)
from brutal_sql.sentences.edge_words import graph_edge_for, real_verb
from brutal_sql.sentences.errors import SkeletonSentenceError
from brutal_sql.sentences.roles import child_name, readable_name
from brutal_sql.sentences.templates import (
    phrase_join,
    phrase_left_branch,
    phrase_table,
)

BRANCH_SEPARATOR = " and "
"""Joins the phrases of branches that leave the same table."""

FULL_STOP = "."

logger = logging.getLogger(__name__)


__all__ = [
    "SkeletonSentenceError",
    "sentence_subjects",
    "skeleton_sentence",
    "slotted_sentence",
    "tree_sentences",
]


def skeleton_sentence(graph: Graph, tree: JoinTree) -> str:
    """Return the sentence for tree, walked from its root, ending in a full stop.

    graph is the annotated graph the tree was built on; it gives each edge's
    verb. Example: customer ANTI orders gives "customer not placed orders.".
    Raises SkeletonSentenceError if graph or tree has the wrong type, or an
    edge of the tree is missing from graph or has no real verb (a placeholder
    such as "TODO"), or two foreign keys between the same tables share a verb
    without distinct role names.
    """
    return slotted_sentence(graph, tree, None)


def slotted_sentence(graph: Graph, tree: JoinTree, slot: SlotPhrase | None) -> str:
    """Return skeleton_sentence(graph, tree), with slot phrased on its SEMI edge.

    A tree rooted at a derived node is read from the node's key table: the
    derived node is a leaf joined INNER, so the query is the same. slot, if
    given, is a value slot on the child of a SEMI edge ("customer with number
    of orders greater than ___"). Raises SkeletonSentenceError as
    skeleton_sentence does.
    """
    _require_graph_and_tree(graph, tree)
    if is_derived_table(graph, tree.root):
        key_table, _ = derived_key_target(graph, graph.get_node(tree.root))
        tree = reroot_tree(graph, tree, key_table)
    root_name = readable_name(tree.root)
    return _subtree_phrase(graph, tree, tree.root, root_name, slot) + FULL_STOP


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
    subjects = sentence_subjects(graph, tree)
    return [_sentence_from(graph, tree, subject) for subject in subjects]


def sentence_subjects(graph: Graph, tree: JoinTree) -> list[str]:
    """Return the tables tree_sentences walks from, in the order it uses them.

    An inner-only tree gives its entity tables (root first, then by name); a
    tree with a LEFT, ANTI or SEMI edge, or an inner-only tree with no entity
    table, gives [tree.root] (the latter logs a warning). Raises
    SkeletonSentenceError if graph or tree has the wrong type.
    """
    _require_graph_and_tree(graph, tree)
    if not _is_inner_only(tree):
        return [tree.root]
    subjects = _entity_subjects(graph, tree)
    if not subjects:
        logger.warning(
            "join tree rooted at %r has no entity table among %r; "
            "using its own root as the subject",
            tree.root,
            list(tree.tables),
        )
        return [tree.root]
    return subjects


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


def _subtree_phrase(
    graph: Graph, tree: JoinTree, table: str, name: str, slot: SlotPhrase | None
) -> str:
    """Return the phrase for table, read as name, and every branch below it."""
    children = _child_edges(tree, table)
    if not children:
        return phrase_table(name)
    branches = [_edge_phrase(graph, tree, edge, name, slot) for edge in children]
    return BRANCH_SEPARATOR.join(branches)


def _edge_phrase(
    graph: Graph, tree: JoinTree, edge: TreeEdge, parent: str, slot: SlotPhrase | None
) -> str:
    """Return the phrase for one edge and the child's branches below it.

    parent is the parent table's readable name. An edge to a derived node is
    phrased by derived.py. A LEFT edge names only its child table, so its verb
    stays next to that table; the child's own branches follow as a clause
    about the child.
    """
    derived = derived_edge_phrase(graph, tree, edge, parent, slot)
    if derived is not None:
        return derived
    graph_edge = graph_edge_for(graph, edge)
    verb = real_verb(edge, graph_edge)
    child = child_name(graph, edge, graph_edge)
    below = _subtree_phrase(graph, tree, edge.child_table, child, slot)
    if edge.join_type is JoinType.LEFT and _child_edges(tree, edge.child_table):
        return phrase_left_branch(parent, verb, child, below)
    return phrase_join(edge.join_type, parent, verb, below)


def _child_edges(tree: JoinTree, table: str) -> list[TreeEdge]:
    """Return the edges leaving table, sorted by edge_id then join type."""
    leaving = [edge for edge in tree.edges if edge.parent_table == table]
    return sorted(leaving, key=lambda edge: (edge.edge_id, edge.join_type.value))
