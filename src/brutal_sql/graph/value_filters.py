"""Value-slot variants of join trees: filter on a summary (pattern 7).

"Customers with more than 3 orders" is customer SEMI orders_by_customer with
a value slot on the summary's COUNT column:

    WHERE EXISTS (SELECT 1 FROM (<orders_by_customer>) AS orders_by_customer
                  WHERE orders_by_customer.customer_id = customer.id
                    AND orders_by_customer.count_orders {op1} {value1})

For each SEMI edge to a derived node, each of that node's COUNT and AGG
columns gives one variant holding one value slot (value1 / op1). A tree with
two such edges gets one variant per edge and column, never a combination.
The key column gets no slot. Variants are kept apart from the join trees, so
the trees, their canonical keys and their counts do not change.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from brutal_sql.graph.aggregation_shape import TableColumn
from brutal_sql.graph.join_tree import JoinTree, JoinTreeError, JoinType, TreeEdge
from brutal_sql.graph.output_tables import edges_outward, output_tables
from brutal_sql.graph.schema_graph import Graph
from brutal_sql.graph.value_slot import ValueSlot, ValueSlotError, ValueType


@dataclass(frozen=True)
class ValueSlotVariant:
    """A join tree plus the value slots that filter it."""

    tree: JoinTree
    value_slots: tuple[ValueSlot, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.tree, JoinTree):
            raise ValueSlotError(f"not a JoinTree: {self.tree!r}")
        object.__setattr__(self, "value_slots", tuple(self.value_slots))
        if not self.value_slots:
            raise ValueSlotError("a value-slot variant needs at least one slot")
        for slot in self.value_slots:
            if not isinstance(slot, ValueSlot):
                raise ValueSlotError(f"not a ValueSlot: {slot!r}")
        ids = [slot.slot_id for slot in self.value_slots]
        if len(set(ids)) != len(ids):
            raise ValueSlotError(f"value slot ids repeat: {ids!r}")


def value_slot_columns(graph: Graph, tree: JoinTree) -> list[TableColumn]:
    """Return the columns a value slot may sit on, in tree order.

    These are the COUNT and AGG columns of each derived node that is the
    child of a SEMI edge whose parent is in the outer query.
    Raises JoinTreeError if tree is not a JoinTree.
    """
    return [
        TableColumn(edge.child_table, column)
        for edge in semi_edges_to_derived_nodes(graph, tree)
        for column in graph.get_node(edge.child_table).derived_from.column_names[1:]
    ]


def semi_edges_to_derived_nodes(graph: Graph, tree: JoinTree) -> list[TreeEdge]:
    """Return the tree's outer SEMI edges whose child is a derived node."""
    if not isinstance(tree, JoinTree):
        raise JoinTreeError(f"not a JoinTree: {tree!r}")
    outer = set(output_tables(tree))
    return [
        edge
        for edge in edges_outward(tree)
        if edge.join_type is JoinType.SEMI
        and edge.parent_table in outer
        and graph.get_node(edge.child_table).is_derived
    ]


def value_slot_variants(graph: Graph, tree: JoinTree) -> list[ValueSlotVariant]:
    """Return one variant per value-slot column of tree, each with slot value1.

    The slots are type number: a COUNT is an integer and an AGG slot sits on
    a measure column. Returns [] for a tree with no SEMI edge to a derived
    node. Raises JoinTreeError if tree is not a JoinTree.
    """
    return [
        ValueSlotVariant(tree, (ValueSlot("value1", column, ValueType.NUMBER),))
        for column in value_slot_columns(graph, tree)
    ]


def generate_value_slot_variants(
    graph: Graph, trees: Iterable[JoinTree]
) -> list[ValueSlotVariant]:
    """Return the value-slot variants of every tree, tree by tree."""
    return [variant for tree in trees for variant in value_slot_variants(graph, tree)]
