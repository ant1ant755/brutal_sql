"""A question that asks for a total of a column is answered with its SUM (ANT-134).

"the product with the lowest total quantity" asks for SUM(quantity) per
product. A version that never sums quantity answers another question:
"products, lowest unit price" (one MIN over every product), or one order
item's quantity. asked_totals finds the "total <column>" and "sum of
[the] <column>" phrases of a question (total_rows.TOTAL_OF), each with the
columns its words name; drops_total says a version sums none of the columns
of one of them, so answer_with_operators refuses it.

A phrase that is itself a column's name ("total amount" of total_amount)
asks for that column, not a total: it is left out. So is a version whose
rows are already one per the column's own table (row_table): a plain tree
of "order items" answers "the order item with the lowest total quantity"
with the column itself, because each group holds one row.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph, TableColumn
from brutal_sql.runtime.answer import AnswerError
from brutal_sql.runtime.operators.sql_clauses import joined_tables
from brutal_sql.runtime.operators.total_rows import (
    TOTAL_OF,
    first_table_named,
    words_pattern,
)
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.sentences.roles import readable_name

SUM_CALL = re.compile(r'SUM\((?:DISTINCT )?"((?:[^"]|"")+)"\."((?:[^"]|"")+)"\)')


@dataclass(frozen=True)
class AskedTotal:
    """A "total <column>" phrase of a question and the columns it names.

    row_table is the table a candidate may read one row of per total: the
    first table the question names, when the phrase names a column of it;
    None otherwise.
    """

    phrase: str
    columns: tuple[TableColumn, ...]
    row_table: str | None = None


def asked_totals(question: str, graph: Graph) -> tuple[AskedTotal, ...]:
    """Return the total phrases of question, in question order.

    Raises AnswerError if question is not a string or graph not a Graph.
    """
    if not isinstance(question, str) or not isinstance(graph, Graph):
        raise AnswerError("asked_totals needs the question and a Graph")
    columns = _columns_by_words(graph)
    names = set(columns)
    found: dict[tuple[int, str], set[TableColumn]] = {}
    for words, named in columns.items():
        for match in re.finditer(_pattern(words), question, re.IGNORECASE):
            phrase = " ".join(match.group(0).lower().split())
            if not _names_a_column(phrase, names):
                found.setdefault((match.start(), phrase), set()).update(named)
    subject = first_table_named(graph, question)
    return tuple(
        AskedTotal(phrase, tuple(sorted(named, key=str)), _row_table(subject, named))
        for (_, phrase), named in sorted(found.items())
    )


def drops_total(version: Version, totals: Sequence[AskedTotal]) -> bool:
    """Return True if, for one of totals, version's SQL sums none of its
    columns and its rows are not one per the phrase's own table
    (holds_one_row). Raises AnswerError if version is not a Version or
    totals is not a sequence of AskedTotal."""
    if not isinstance(version, Version):
        raise AnswerError("drops_total needs a Version")
    if not isinstance(totals, Sequence) or not all(
        isinstance(total, AskedTotal) for total in totals
    ):
        raise AnswerError("totals must be a sequence of AskedTotal")
    summed = {
        TableColumn(table.replace('""', '"'), column.replace('""', '"'))
        for table, column in SUM_CALL.findall(version.candidate.sql_template)
    }
    return any(
        not summed & set(total.columns) and not holds_one_row(version.candidate, total)
        for total in totals
    )


def holds_one_row(candidate: Candidate, total: AskedTotal) -> bool:
    """Return True if the candidate is a plain join tree of the phrase's
    own table, so each of its rows already holds that total."""
    if total.row_table is None or candidate.is_aggregation:
        return False
    return joined_tables(candidate.sql_template) == {total.row_table}


def _row_table(subject: str | None, named: set[TableColumn]) -> str | None:
    """Return subject when the phrase names a column of it, else None."""
    return subject if any(column.table == subject for column in named) else None


def _pattern(words: str) -> str:
    """Return the TOTAL_OF pattern of a column's readable words."""
    return TOTAL_OF.format(words=words_pattern(words))


def _names_a_column(phrase: str, names: set[str]) -> bool:
    """Return True if the phrase is itself a column's readable name, as
    written or plural ("total amount", "total amounts")."""
    return any(re.fullmatch(words_pattern(name), phrase) for name in names)


def _columns_by_words(graph: Graph) -> dict[str, set[TableColumn]]:
    """Return each readable column name (lower case) of the graph's real
    tables, with the columns it names."""
    columns: dict[str, set[TableColumn]] = {}
    for node in graph.nodes:
        if node.mirror_of is not None or node.derived_from is not None:
            continue
        for attribute in node.attributes:
            words = readable_name(attribute.readable_name).lower()
            columns.setdefault(words, set()).add(TableColumn(node.name, attribute.name))
    return columns
