"""Phrases for the edges of a join tree that reach a derived node (M4.10).

A derived node (e.g. orders_by_customer, the orders of each customer) is read
by what it holds, never by its generated name:

==============================  ==============================================
Case                            Example
==============================  ==============================================
INNER                           customer with number of orders
AGG slot column                 customer with aggregate of total amount of
                                orders
LEFT (COUNT zero-filled)        customer with number of orders, including none
SEMI with a value slot          customer with number of orders greater than ___
ANTI / SEMI, no value slot      read as the source table: customer not placed
                                orders (graph/derived_key.py drops the
                                duplicate tree)
==============================  ==============================================

A derived node with several items names each, joined by " and ": "customer
with number of orders and aggregate of total amount of orders". The COUNT
reads "number of <source>", an AGG slot "aggregate of <measure> of <source>";
"aggregate" is the same placeholder as in aggregation sentences, rewritten at
runtime (M5). A LEFT edge adds ", including none" whatever the items: a
customer with no orders is kept (its COUNT reads 0, an AGG slot NULL).
"""

from dataclasses import replace
from typing import NamedTuple

from brutal_sql.graph import (
    OPERATORS,
    ColumnRole,
    EntityNode,
    Graph,
    JoinTree,
    JoinType,
    TableColumn,
    TreeEdge,
    filtering_derived_nodes,
    source_edge_id,
)
from brutal_sql.sentences.edge_words import graph_edge_for, real_verb
from brutal_sql.sentences.errors import SkeletonSentenceError
from brutal_sql.sentences.roles import child_name, readable_name
from brutal_sql.sentences.templates import phrase_join

OPERATOR_WORDS = {
    ">": "greater than",
    ">=": "at least",
    "<": "less than",
    "<=": "at most",
    "=": "equal to",
    "<>": "not equal to",
}
"""The words for each value slot operator."""

BLANK = "___"
"""Stands for the value the question supplies."""

INCLUDING_NONE = ", including none"
ITEM_SEPARATOR = " and "


class SlotPhrase(NamedTuple):
    """A value slot to phrase: the derived column it filters, and its operator."""

    column: TableColumn
    operator: str


def derived_column_phrase(graph: Graph, column: TableColumn) -> str:
    """Return the words for a derived node's COUNT or AGG column.

    "number of orders" for orders_by_customer.count_orders, "aggregate of
    total amount of orders" for the agg1 column on orders.total_amount.
    Raises SkeletonSentenceError if column is not a COUNT or AGG column of a
    derived node of graph.
    """
    if not isinstance(column, TableColumn):
        raise SkeletonSentenceError(f"not a TableColumn: {column!r}")
    node = _derived_node(graph, column.table)
    attribute = next(
        (each for each in node.attributes if each.name == column.column), None
    )
    if attribute is None or attribute.role is not ColumnRole.MEASURE:
        raise SkeletonSentenceError(
            f"{column} is not a COUNT or AGG column of derived node {node.name!r}"
        )
    words = readable_name(attribute.readable_name)
    if column.column == node.derived_from.count_output_column:
        return words
    return f"{words} of {readable_name(node.derived_from.source_table)}"


def derived_items_phrase(graph: Graph, node_name: str) -> str:
    """Return every COUNT and AGG column of a derived node, joined by " and ".

    Raises SkeletonSentenceError if node_name is not a derived node of graph.
    """
    node = _derived_node(graph, node_name)
    columns = node.derived_from.column_names[1:]
    phrases = [derived_column_phrase(graph, TableColumn(node_name, c)) for c in columns]
    return ITEM_SEPARATOR.join(phrases)


def value_slot_phrase(graph: Graph, parent: str, slot: SlotPhrase) -> str:
    """Return "<parent> with <column words> <operator words> ___".

    Raises SkeletonSentenceError for an unknown operator or a column that is
    not a COUNT or AGG column of a derived node.
    """
    if not isinstance(slot, SlotPhrase) or slot.operator not in OPERATOR_WORDS:
        raise SkeletonSentenceError(
            f"value slot needs one of the operators {', '.join(OPERATORS)}"
        )
    words = derived_column_phrase(graph, slot.column)
    return f"{parent} with {words} {OPERATOR_WORDS[slot.operator]} {BLANK}"


def derived_edge_phrase(
    graph: Graph,
    tree: JoinTree,
    edge: TreeEdge,
    parent: str,
    slot: SlotPhrase | None = None,
) -> str | None:
    """Return the phrase for edge if its child is a derived node, else None.

    parent is the parent's readable name. slot, if given, is the value slot on
    the child of a SEMI edge. Raises SkeletonSentenceError as the phrases do.
    """
    if not is_derived_table(graph, edge.child_table):
        return None
    if slot is not None and _is_slotted(edge, slot):
        return value_slot_phrase(graph, parent, slot)
    if edge.child_table in filtering_derived_nodes(graph, tree):
        return _source_phrase(graph, edge, parent)
    phrase = f"{parent} with {derived_items_phrase(graph, edge.child_table)}"
    if edge.join_type is JoinType.LEFT:
        return phrase + INCLUDING_NONE
    return phrase


def is_derived_table(graph: Graph, name: str) -> bool:
    """True when graph has a node called name and it is a derived node."""
    node = next((each for each in graph.nodes if each.name == name), None)
    return node is not None and node.is_derived


def _is_slotted(edge: TreeEdge, slot: SlotPhrase) -> bool:
    """True when slot sits on edge's child and edge is a SEMI join."""
    return edge.join_type is JoinType.SEMI and slot.column.table == edge.child_table


def _source_phrase(graph: Graph, edge: TreeEdge, parent: str) -> str:
    """Return the phrase of edge read as a join to the derived node's source.

    The derived node is a leaf, so its source is phrased on its own, with the
    verb of the source's foreign key walked from parent.
    """
    node = graph.get_node(edge.child_table)
    source_edge = replace(
        edge,
        edge_id=source_edge_id(graph, node),
        child_table=node.derived_from.source_table,
    )
    walked = graph_edge_for(graph, source_edge)
    verb = real_verb(source_edge, walked)
    return phrase_join(
        edge.join_type, parent, verb, child_name(graph, source_edge, walked)
    )


def _derived_node(graph: Graph, name: str) -> EntityNode:
    """Return the derived node called name; raise SkeletonSentenceError if none."""
    if not isinstance(graph, Graph):
        raise SkeletonSentenceError(f"not a Graph: {graph!r}")
    node = next((each for each in graph.nodes if each.name == name), None)
    if node is None or not node.is_derived:
        raise SkeletonSentenceError(f"{name!r} is not a derived node of graph")
    return node
