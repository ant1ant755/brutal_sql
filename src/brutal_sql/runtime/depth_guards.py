"""When a deeper per-group candidate may be used, and which ones (ANT-128).

pipeline_depth brings in candidates from below the top-k for a per-group
hint. A deeper candidate was picked for its operator, not for its
sentence, so it must not be able to answer a question it only partly
reads. Two guards, both strict:

* is_plain_question: the question asks only for the per-group reading.
  It has no extracted value (no number other than the operator's own N,
  no date, money or label), and every word is accounted for: a word of a
  hint, of a graph table or column name, or one of a few function words
  ("the", "of", "per", ...). A name, a place or any other word the
  pipeline cannot apply ("Alice", "UK", "contain") means no deeper
  candidate is used, so the question is answered (or refused) as from
  the top-k alone.
* keeps_ranked_rows: the candidate's rows are exactly the rows of the
  table the operator ranks (window_rows.rows_are_table_rows on that
  table): that table alone, or with only joins that add and drop no row.
  "customer JOIN orders JOIN order_items" holds order_items rows, so a
  top-N over orders would see an order once per item: refused.
  names_every_table: every table word of the question ("orders",
  "items", "ordered") names a table of the candidate.

What this guarantees for a deeper version: it reads every word of the
question, and the operator ranks each row of its table exactly once.
"""

import re

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import Operator
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.sql_clauses import joined_tables
from brutal_sql.runtime.operators.window_rows import rows_are_table_rows
from brutal_sql.runtime.value_model import Value
from brutal_sql.runtime.value_negations import is_table_word, table_words
from brutal_sql.sentences.roles import readable_name

FUNCTION_WORDS = frozenset(
    {"the", "a", "an", "of", "for", "per", "each", "every", "by", "show", "list"}
)
"""Words a plain per-group question may hold besides hint and graph words."""
WORD = re.compile(r"[a-z0-9]+")
WINDOW_CALL = re.compile(r"\w+\(([^()]*)\) OVER \(([^()]*)\)")
QUOTED_TABLE = re.compile(r'"((?:[^"]|"")+)"\."')


def is_plain_question(
    question: str, hints: tuple[Hint, ...], values: tuple[Value, ...], graph: Graph
) -> bool:
    """Return True if the question has no value and only known words."""
    if values:
        return False
    known = _hint_words(hints) | _column_words(graph) | FUNCTION_WORDS
    tables = table_words(graph)
    return all(
        word in known or is_table_word(word, tables)
        for word in WORD.findall(question.lower().replace("'s", ""))
    )


def names_every_table(question: str, candidate: Candidate, graph: Graph) -> bool:
    """Return True if every table word of the question is a word of one of
    the candidate's tables."""
    tables = table_words(graph)
    held = frozenset(
        singular(part)
        for table in joined_tables(candidate.sql_template)
        for part in readable_name(table).split()
    )
    return all(
        is_table_word(word, held)
        for word in WORD.findall(question.lower().replace("'s", ""))
        if is_table_word(word, tables)
    )


def keeps_ranked_rows(
    graph: Graph, operator: Operator, candidate: Candidate, parameters: dict
) -> bool:
    """Return True if the candidate's rows are exactly the rows of the
    table the operator ranks with parameters, each once."""
    table = ranked_table(operator.apply(candidate, parameters).sql_template)
    return table is not None and rows_are_table_rows(
        graph, candidate.sql_template, table
    )


def ranked_table(sql: str) -> str | None:
    """Return the table of the first window call of sql: the table of its
    argument (SUM("t"."c") OVER ...), or with no argument (ROW_NUMBER())
    the table of its ORDER BY column; None if there is none."""
    call = WINDOW_CALL.search(sql)
    if call is None:
        return None
    argument, clause = call.groups()
    if not QUOTED_TABLE.search(argument) and "ORDER BY " in clause:
        argument = clause.split("ORDER BY ", 1)[1]
    found = QUOTED_TABLE.search(argument)
    return None if found is None else found.group(1).replace('""', '"')


def _hint_words(hints: tuple[Hint, ...]) -> frozenset[str]:
    """Return the lower-case words of every hint's matched text."""
    return frozenset(
        word
        for hint in hints
        for matched in hint.words
        for word in WORD.findall(matched.text.lower())
    )


def _column_words(graph: Graph) -> frozenset[str]:
    """Return the words of every column name of the graph, as written and
    singular."""
    words = {
        word
        for node in graph.nodes
        for attribute in node.attributes
        for name in (attribute.name, attribute.readable_name)
        for word in WORD.findall(readable_name(name).lower())
    }
    return frozenset(words | {singular(word) for word in words})
