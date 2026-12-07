"""Aggregation phrases: the sentence for one aggregation shape (M2).

The sentence is the skeleton of the shape's join tree with one phrase per
aggregate and per GROUP BY column added before its full stop:

* AGG slot: ``aggregate of <column>`` ("aggregate of total amount");
* COUNT(DISTINCT table.primary key): ``number of <table>`` ("number of
  orders");
* COUNT(DISTINCT another key column): ``number of distinct <column>``;
* COUNT(*): ``number of <table> rows`` ("number of orders rows");
* GROUP BY column: ``by <column>`` ("by country").

Order: AGG slots (agg1, agg2... as the shape lists them), then COUNT items,
then GROUP BY columns. "customer placed orders, aggregate of total amount,
number of orders, by country."

"aggregate" is a neutral placeholder: the nth "aggregate of" belongs to the
nth AGG slot, and at runtime (M5) the AGG fill step rewrites it to "total",
"average", "highest" or "lowest".

A column is read by its graph attribute's ``readable_name``, "_" read as a
space. When two columns the tree can group or aggregate on (or that the shape
uses) share a readable name, both are named with their table in front ("by
customer id", "by orders id"); a column that then clashes with a prefixed
name gets its table too ("by orders customer id"). So different shapes of one
tree never get the same sentence. If two columns still read the same,
AggregationPhraseError is raised.
"""

from collections import Counter

from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    CountItem,
    EntityAttribute,
    Graph,
    TableColumn,
    eligible_group_columns,
    measure_columns,
)
from brutal_sql.sentences.errors import AggregationPhraseError
from brutal_sql.sentences.roles import readable_name
from brutal_sql.sentences.skeleton import FULL_STOP, skeleton_sentence

AGGREGATE_WORD = "aggregate"
"""Placeholder for the AGG slot's function; M5 rewrites it ("total", ...)."""

PHRASE_SEPARATOR = ", "


def aggregation_sentence(graph: Graph, shape: AggregationShape) -> str:
    """Return the sentence for shape: skeleton, aggregates, then GROUP BY.

    graph is the annotated graph the shape was built on. Example: customer
    INNER orders with an AGG slot on orders.total_amount, a distinct count of
    orders.id and GROUP BY customer.country gives "customer placed orders,
    aggregate of total amount, number of orders, by country.". Raises
    AggregationPhraseError if graph or shape has the wrong type, a table of
    the shape is not in graph, or two columns read the same even with their
    table in front; SkeletonSentenceError if the tree has no sentence (e.g. an
    edge with a placeholder verb).
    """
    _require_inputs(graph, shape)
    skeleton = skeleton_sentence(graph, shape.tree)
    names = column_names(graph, shape)
    phrases = [
        *(_slot_phrase(slot, names) for slot in shape.agg_slots),
        *(_count_phrase(graph, item, names) for item in shape.count_items),
        *(f"by {names[column]}" for column in shape.group_columns),
    ]
    stem = skeleton[: -len(FULL_STOP)]
    return stem + PHRASE_SEPARATOR + PHRASE_SEPARATOR.join(phrases) + FULL_STOP


def column_names(graph: Graph, shape: AggregationShape) -> dict[TableColumn, str]:
    """Return the words for each column the shape's tree can phrase.

    Covers the tree's groupable and measure columns and the shape's own
    columns. Columns whose words clash get their table in front, repeated
    until no unprefixed column clashes ("customer id" for customer.id, then
    "orders customer id" for orders.customer_id). Raises
    AggregationPhraseError if two columns still read the same.
    """
    columns = list(
        dict.fromkeys([*_tree_columns(graph, shape), *_shape_columns(shape)])
    )
    names = {column: _readable_column(graph, column) for column in columns}
    prefixed: set[TableColumn] = set()
    while clashing := _unprefixed_clashes(names, prefixed):
        for column in clashing:
            names[column] = f"{readable_name(column.table)} {names[column]}"
        prefixed.update(clashing)
    _require_distinct_names(names)
    return names


def _unprefixed_clashes(
    names: dict[TableColumn, str], prefixed: set[TableColumn]
) -> list[TableColumn]:
    """Return the columns not yet prefixed whose words another column shares."""
    counts = Counter(names.values())
    return [
        column
        for column, name in names.items()
        if counts[name] > 1 and column not in prefixed
    ]


def _tree_columns(graph: Graph, shape: AggregationShape) -> list[TableColumn]:
    """Return the tree's groupable columns, then its measure columns."""
    return [
        *eligible_group_columns(graph, shape.tree),
        *measure_columns(graph, shape.tree),
    ]


def _shape_columns(shape: AggregationShape) -> list[TableColumn]:
    """Return the columns the shape names: groups, slots, distinct counts."""
    return [
        *shape.group_columns,
        *(TableColumn(slot.table, slot.column) for slot in shape.agg_slots),
        *(
            TableColumn(item.table, item.key_column)
            for item in shape.count_items
            if item.key_column is not None
        ),
    ]


def _slot_phrase(slot: AggSlot, names: dict[TableColumn, str]) -> str:
    """Return "aggregate of <column>" for an AGG slot."""
    return f"{AGGREGATE_WORD} of {names[TableColumn(slot.table, slot.column)]}"


def _count_phrase(graph: Graph, item: CountItem, names: dict[TableColumn, str]) -> str:
    """Return "number of <table>", "... <table> rows" or "... distinct <column>"."""
    table = readable_name(item.table)
    if item.key_column is None:
        return f"number of {table} rows"
    if tuple(graph.get_node(item.table).primary_key) == (item.key_column,):
        return f"number of {table}"
    return f"number of distinct {names[TableColumn(item.table, item.key_column)]}"


def _readable_column(graph: Graph, column: TableColumn) -> str:
    """Return the column's readable name from the graph, "_" read as a space."""
    return readable_name(_attribute(graph, column).readable_name)


def _attribute(graph: Graph, column: TableColumn) -> EntityAttribute:
    """Return the graph attribute for column; raise if the graph lacks it."""
    node = graph.get_node(column.table)
    for attribute in node.attributes:
        if attribute.name == column.column:
            return attribute
    raise AggregationPhraseError(f"column {column} is not in the graph")


def _require_distinct_names(names: dict[TableColumn, str]) -> None:
    """Raise AggregationPhraseError if two columns read the same."""
    counts = Counter(names.values())
    clashes = sorted(str(c) for c, name in names.items() if counts[name] > 1)
    if clashes:
        raise AggregationPhraseError(
            f"columns {clashes!r} read the same even with their table in front; "
            "give them distinct readable names (column comments)"
        )


def _require_inputs(graph: object, shape: object) -> None:
    """Raise AggregationPhraseError unless shape is an AggregationShape on graph."""
    if not isinstance(graph, Graph):
        raise AggregationPhraseError(f"not a Graph: {graph!r}")
    if not isinstance(shape, AggregationShape):
        raise AggregationPhraseError(f"not an AggregationShape: {shape!r}")
    known = {node.name for node in graph.nodes}
    missing = sorted(set(shape.tree.tables) - known)
    if missing:
        raise AggregationPhraseError(
            f"tables {missing!r} of the shape are not in graph"
        )
