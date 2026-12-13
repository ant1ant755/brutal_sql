"""Attribute phrases: name the columns a question wants back, up to max_attrs.

A skeleton sentence ("customer not placed orders.") says how tables join, not
which columns come back. Each attribute variant adds 0 up to ``max_attrs``
phrases, one per column, and selects exactly those columns:

==========================  ===============================  ===============
Column role                 Phrase                           Example
==========================  ===============================  ===============
date                        ``on <readable name>``           on ordered at
measure, category, text     ``with <readable name>``         with country
key, or no role             no phrase                        —
==========================  ===============================  ===============

Only columns of the tree's output tables get a phrase, never a column inside
an ANTI or SEMI branch (see ``graph.output_tables``). The readable name is the
graph attribute's ``readable_name`` (column comment, else column name), with
"_" read as a space. Two phrasable columns with the same readable name are
named with their table in front ("with managers name"), so different SQL
never gets the same sentence.

Variants come in a stable order: ``_v0`` is the bare sentence, then every
single phrase, then pairs, then triples... Within a size the sets follow
``itertools.combinations`` over the phrasable columns, which are ordered by
output table (root first, then breadth-first) and then by column order in the
table. A variant selects the key columns of every output table, then the
COUNT and AGG columns of every derived node among them (M4.10: the sentence
already names those, so they get no phrase of their own), then its own
attribute columns.
"""

from collections import Counter
from itertools import combinations
from typing import NamedTuple

from brutal_sql.graph import (
    ColumnRole,
    EntityAttribute,
    Graph,
    JoinTree,
    TableColumn,
    output_tables,
)
from brutal_sql.sentences.errors import AttributePhraseError
from brutal_sql.sentences.roles import readable_name

DATE_PREPOSITION = "on"
"""Phrase word for a date column: "on ordered at"."""

OTHER_PREPOSITION = "with"
"""Phrase word for a measure, category or text column: "with country"."""

PHRASE_PREPOSITIONS = {
    ColumnRole.DATE: DATE_PREPOSITION,
    ColumnRole.MEASURE: OTHER_PREPOSITION,
    ColumnRole.CATEGORY: OTHER_PREPOSITION,
    ColumnRole.TEXT: OTHER_PREPOSITION,
}
"""Column roles that get a phrase, and the word the phrase starts with."""

PHRASE_SEPARATOR = ", "
FULL_STOP = "."
VARIANT_PREFIX = "_v"


class AttributeVariant(NamedTuple):
    """One sentence variant: its id, its words, and the columns it selects."""

    variant_id: str
    sentence: str
    columns: tuple[TableColumn, ...]


def attribute_variants(
    graph: Graph, tree: JoinTree, sentence: str, max_attrs: int
) -> list[AttributeVariant]:
    """Return the variants of sentence with 0 up to max_attrs attribute phrases.

    sentence is the tree's skeleton sentence, ending in a full stop. For
    customer ANTI orders, with customer columns name and country and
    max_attrs 2, the sentences are "customer not placed orders.", "customer
    not placed orders, with name.", "..., with country." and "..., with name,
    with country.", with ids _v0 to _v3. Raises AttributePhraseError if graph
    or tree has the wrong type, sentence is not a non-blank string ending in
    ".", or max_attrs is not an integer of at least 0.
    """
    _require_inputs(graph, tree, sentence, max_attrs)
    columns = phrasable_columns(graph, tree)
    phrases = _phrases_by_column(graph, columns)
    keys = [*key_columns(graph, tree), *summary_columns(graph, tree)]
    chosen_sets = [
        chosen
        for size in range(min(max_attrs, len(columns)) + 1)
        for chosen in combinations(columns, size)
    ]
    return [
        AttributeVariant(
            f"{VARIANT_PREFIX}{number}",
            _phrased(sentence, [phrases[column] for column in chosen]),
            (*keys, *chosen),
        )
        for number, chosen in enumerate(chosen_sets)
    ]


def phrasable_columns(graph: Graph, tree: JoinTree) -> list[TableColumn]:
    """Return the output tables' date, measure, category and text columns.

    Ordered by output table (root first), then by column order in the table.
    A derived node's COUNT and AGG columns are left out: the skeleton sentence
    already names them ("customer with number of orders"), and every variant
    selects them (summary_columns).
    """
    columns = _output_columns(graph, tree, set(PHRASE_PREPOSITIONS))
    return [column for column in columns if not _is_derived(graph, column)]


def summary_columns(graph: Graph, tree: JoinTree) -> list[TableColumn]:
    """Return the COUNT and AGG columns of the derived nodes among output tables.

    Every attribute variant selects them, after the key columns. Ordered by
    output table, then column order. Empty for a tree without derived nodes.
    """
    columns = _output_columns(graph, tree, {ColumnRole.MEASURE})
    return [column for column in columns if _is_derived(graph, column)]


def _is_derived(graph: Graph, column: TableColumn) -> bool:
    """True when column belongs to a derived node."""
    return graph.get_node(column.table).is_derived


def key_columns(graph: Graph, tree: JoinTree) -> list[TableColumn]:
    """Return the output tables' key columns, by table then column order."""
    return _output_columns(graph, tree, {ColumnRole.KEY})


def _output_columns(
    graph: Graph, tree: JoinTree, roles: set[ColumnRole]
) -> list[TableColumn]:
    """Return the output tables' columns whose role is in roles, in order."""
    return [
        TableColumn(table, attribute.name)
        for table in output_tables(tree)
        for attribute in graph.get_node(table).attributes
        if attribute.role in roles
    ]


def _phrases_by_column(
    graph: Graph, columns: list[TableColumn]
) -> dict[TableColumn, str]:
    """Return the phrase of each column, with its table named on a name clash."""
    names = {column: _column_name(graph, column) for column in columns}
    counts = Counter(names.values())
    return {
        column: _phrase(
            _attribute(graph, column),
            names[column],
            column.table if counts[names[column]] > 1 else None,
        )
        for column in columns
    }


def _phrase(attribute: EntityAttribute, name: str, table: str | None) -> str:
    """Return "on name" or "with name", with the table in front of name if given."""
    preposition = PHRASE_PREPOSITIONS[attribute.role]
    if table is not None:
        name = f"{readable_name(table)} {name}"
    return f"{preposition} {name}"


def _column_name(graph: Graph, column: TableColumn) -> str:
    """Return the column's readable name from the graph, "_" read as a space."""
    return readable_name(_attribute(graph, column).readable_name)


def _attribute(graph: Graph, column: TableColumn) -> EntityAttribute:
    """Return the graph attribute for column."""
    node = graph.get_node(column.table)
    return next(each for each in node.attributes if each.name == column.column)


def _phrased(sentence: str, phrases: list[str]) -> str:
    """Return sentence with the phrases added before its full stop."""
    if not phrases:
        return sentence
    stem = sentence.rstrip()[: -len(FULL_STOP)]
    return stem + PHRASE_SEPARATOR + PHRASE_SEPARATOR.join(phrases) + FULL_STOP


def _require_inputs(
    graph: object, tree: object, sentence: object, max_attrs: object
) -> None:
    """Raise AttributePhraseError unless every input has the expected shape."""
    _require_graph_and_tree(graph, tree)
    if not isinstance(sentence, str) or not sentence.rstrip().endswith(FULL_STOP):
        raise AttributePhraseError(
            f"sentence must be a string ending in {FULL_STOP!r}, got {sentence!r}"
        )
    if sentence.strip() == FULL_STOP:
        raise AttributePhraseError(f"sentence has no words: {sentence!r}")
    if isinstance(max_attrs, bool) or not isinstance(max_attrs, int) or max_attrs < 0:
        raise AttributePhraseError(
            f"max_attrs must be an integer of at least 0, got {max_attrs!r}"
        )


def _require_graph_and_tree(graph: object, tree: object) -> None:
    """Raise AttributePhraseError unless tree is a JoinTree of tables in graph."""
    if not isinstance(graph, Graph):
        raise AttributePhraseError(f"not a Graph: {graph!r}")
    if not isinstance(tree, JoinTree):
        raise AttributePhraseError(f"not a JoinTree: {tree!r}")
    known = {node.name for node in graph.nodes}
    missing = sorted(set(tree.tables) - known)
    if missing:
        raise AttributePhraseError(f"tables {missing!r} of the tree are not in graph")
