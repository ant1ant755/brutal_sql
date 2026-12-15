"""Find the enum labels of a question and the columns they belong to (M5.04).

The labels come from the graph (EntityAttribute.enum_values, M5.03); no
table data is read. A label matches whole-word and case-insensitive:

    "orders with status PENDING" -> "pending" on orders.status

A label that several columns have returns all of them, mirror columns
included, in graph order. When labels overlap ("shipped" inside "partially
shipped") the longest match wins. Empty labels are never matched.

Whole-word matching means a short or common label ("in", "a", "new")
also matches ordinary words of the question. The WHERE operator (M5.05)
must tolerate such stray matches: it keeps only labels on the candidate's
columns, and the re-score decides between the versions.
"""

import re

from brutal_sql.graph import Graph, TableColumn
from brutal_sql.runtime.value_model import Value, ValueKind, drop_contained, words_of


def enum_label_columns(graph: Graph) -> dict[str, tuple[TableColumn, ...]]:
    """Return each non-empty enum label of the graph with the columns that have it."""
    index: dict[str, list[TableColumn]] = {}
    for node in graph.nodes:
        for attribute in node.attributes:
            for label in attribute.enum_values:
                if label:
                    column = TableColumn(node.name, attribute.name)
                    index.setdefault(label, []).append(column)
    return {label: tuple(columns) for label, columns in index.items()}


def find_enum_values(question: str, graph: Graph) -> list[Value]:
    """Return the enum labels found in the question, ordered by position."""
    found = [
        Value(ValueKind.ENUM, label, words_of(question, *match.span()), columns)
        for label, columns in enum_label_columns(graph).items()
        for match in _label_pattern(label).finditer(question)
    ]
    found = drop_contained(found)
    return sorted(found, key=lambda value: (value.words.start, value.value))


def _label_pattern(label: str) -> re.Pattern[str]:
    """Return a whole-word, case-insensitive pattern for one label."""
    return re.compile(r"(?<!\w)" + re.escape(label) + r"(?!\w)", re.IGNORECASE)
