"""The subject that says whose previous row "their" means (ANT-133).

"customers who ordered more than 30 days after their previous order" has
no partition word, but its subject does the job: "their" is the
customers', so the day gap is taken per customer. subject_window_hint
reads this one shape, right before the day-gap form (window_day_gap.py):

    <subject>  who | that  <clause>  <the day-gap form with "their">

and gives a "previous" window hint whose partition is the subject word
made singular ("customer") and whose words are the subject, the clause
and "previous". Like possessive_window_hint, it only reads words; the
window operator then checks it on the graph and the candidate
(subject_fits), or does not apply:

* the subject is the full name of a graph table (singular or plural)
  other than the row table, and the row table has a foreign key to it
  (orders.customer_id -> customer), so a group is one subject row's rows;
* the clause is "who" / "that" and the row table's own verb ("ordered"
  for orders, "complained" for complaints: a word ending in "ed" whose
  stem starts the row table's singular name), or one of PLACING_VERBS, an
  optional "a" / "an" and the row table's name ("placed an order");
* the candidate shows a column of the subject table ("customers who ..."
  asks for customers), so a candidate of orders alone does not apply;
* the hint has a day gap: without its number the hint is not used.

The answer is one row per subject row: distinct_subject keeps only the
subject table's columns of the windowed rows, DISTINCT, so a customer with
two qualifying orders is listed once ("customers who ..." asks for
customers, as main's "customers who ordered" does), and the sentence says
so: "each customer with an order more than 30 days after their previous
order.". The candidate must show the subject's primary key, so the
DISTINCT never merges two subject rows.

Every other word of the question must still be the form's, the row
table's or a filler word (window_day_gap.has_only_form_words): "customers
from UK who ordered ..." keeps "from UK" and is refused. Nothing here is
written into SQL: choose_partition matches the partition word against the
candidate's own output columns.
"""

import dataclasses
import re
from types import MappingProxyType

from brutal_sql.candidates import Candidate
from brutal_sql.graph import EdgeType, Graph
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError, Rewrite
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.ratio_words import plural
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.window_columns import WindowChoice, WindowRequest
from brutal_sql.runtime.operators.window_day_gap import COMPARISON_PHRASES
from brutal_sql.runtime.operators.window_sql import WINDOWED
from brutal_sql.runtime.operators.window_words import (
    WINDOW,
    table_named_after,
    table_names,
)
from brutal_sql.sql.identifiers import quote_identifier

SUBJECT_RULE = "subject_previous"
SUBJECT_PREVIOUS = re.compile(
    r"(?<!\w)(?P<subject>[a-z_]+)\s+"
    r"(?P<clause>(?:who|that)\s+[a-z]+(?:\s+[a-z]+){0,2})\s+"
    r"(?=(?:more\s+than|less\s+than|at\s+least|at\s+most)\s+\d+\s+days?\s+"
    r"(?:since|after)\s+their\s+(?P<kind>previous)(?!\w))",
    re.IGNORECASE,
)
"""'customers who ordered ' right before 'more than 30 days after their
previous'."""
PLACING_VERBS = frozenset(
    {"placed", "made", "had", "filed", "raised", "submitted", "logged"}
)
"""Verbs that take the row table's name: "placed an order"."""
ARTICLES = frozenset({"a", "an"})
MIN_STEM = 4
"""The shortest verb stem that may name a row table ("order" of "ordered")."""


def subject_window_hint(question: object) -> Hint | None:
    """Return a "previous" window hint for "<subject> who <clause> <day gap
    with their>", partitioned by the subject word made singular.

    None when question is not a string or has no such phrase.
    """
    if not isinstance(question, str):
        return None
    match = SUBJECT_PREVIOUS.search(question)
    if match is None:
        return None
    partition = singular(match.group("subject"))
    parameters = MappingProxyType({"kind": "previous", "partition": partition})
    words = tuple(
        MatchedWords(match.group(name), match.start(name), match.end(name))
        for name in ("subject", "clause", "kind")
    )
    return Hint(WINDOW, parameters, words, SUBJECT_RULE)


def subject_fits(
    graph: Graph, candidate: Candidate, request: WindowRequest, choice: WindowChoice
) -> bool:
    """Return True if request's hint is not a subject hint, or it is one
    that fits the graph and the candidate, as the module docstring says."""
    hint = request.hint
    if hint.rule != SUBJECT_RULE:
        return True
    if request.day_gap is None or len(hint.words) != 3:
        return False
    subject = table_named(graph, hint.words[0].text)
    row = choice.row_table
    if subject is None or not has_key_to(graph, row, subject):
        return False
    clause = hint.words[1].text.lower().split()[1:]
    return clause_names_rows(clause, row) and shows_key(graph, candidate, subject)


def clause_names_rows(words: list[str], row: str) -> bool:
    """Return True if words are the row table's verb, or a placing verb, an
    optional article and the row table's name."""
    if len(words) == 1:
        return is_row_verb(words[0], row)
    if not words:
        return False
    rest = words[2:] if words[1] in ARTICLES else words[1:]
    return words[0] in PLACING_VERBS and " ".join(rest) in all_names(row)


def is_row_verb(word: str, row: str) -> bool:
    """Return True if word ends in "ed" and its stem starts the row table's
    singular name: "ordered" for orders, "complained" for complaints."""
    if not word.endswith("ed"):
        return False
    name = table_names(row)[-1]
    stems = (word[:-2], word[:-1])
    return any(len(stem) >= MIN_STEM and name.startswith(stem) for stem in stems)


def table_named(graph: Graph, word: str) -> str | None:
    """Return the physical graph table word is the full name of, or None."""
    lowered = word.lower()
    return next(
        (
            node.name
            for node in graph.nodes
            if node.mirror_of is None and node.derived_from is None
            if lowered in all_names(node.name)
        ),
        None,
    )


def has_key_to(graph: Graph, row: str, subject: str) -> bool:
    """Return True if subject is another table the row table has a
    one-column foreign key to."""
    node = next((node for node in graph.nodes if node.name == row), None)
    return (
        node is not None
        and subject != row
        and any(
            edge.edge_type is EdgeType.FORWARD
            and edge.target_table == subject
            and not edge.extra_column_pairs
            for edge in node.edges
        )
    )


def shows_table(graph: Graph, candidate: Candidate, table: str) -> bool:
    """Return True if a plain output column of candidate is on table."""
    return any(
        item.column.table == table and not item.is_aggregate
        for item in output_items(graph, candidate)
    )


def shows_key(graph: Graph, candidate: Candidate, table: str) -> bool:
    """Return True if candidate shows every primary key column of table, so
    a DISTINCT over its columns never merges two of its rows."""
    node = next((node for node in graph.nodes if node.name == table), None)
    if node is None or not node.primary_key:
        return False
    shown = {
        item.column.column
        for item in output_items(graph, candidate)
        if item.column.table == table and not item.is_aggregate
    }
    return set(node.primary_key) <= shown


def all_names(table: str) -> set[str]:
    """Return a table's names, singular and plural."""
    names = table_names(table)
    return {*names, *(plural(name) for name in names)}


def distinct_subject(
    graph: Graph, candidate: Candidate, request: WindowRequest, found: Rewrite
) -> Rewrite:
    """Return found with only the subject table's output columns of the
    windowed rows, DISTINCT: one row per subject row, and a sentence that
    says so ("each customer with an order more than 30 days after their
    previous order.").

    The windowed subquery's columns are renamed after the output columns
    ("customer.id", "orders.id", ...), as two tables may share a column
    name. Raises OperatorError if the candidate shows no subject column,
    request has no day gap, or found is not a wrapped window.
    """
    subject = table_named(graph, request.hint.words[0].text)
    names = [
        item.name
        for item in output_items(graph, candidate)
        if item.column.table == subject and not item.is_aggregate
    ]
    columns, value = found.output_columns, request.day_gap
    if not names or columns is None or value is None:
        raise OperatorError("the candidate shows no column of the subject table")
    sql = distinct_sql(found.sql_template, tuple(names), columns)
    row = _row_table(graph, request)
    sentence = subject_sentence(subject, row, value.comparison, value.value)
    return dataclasses.replace(
        found,
        sql_template=sql,
        output_columns=tuple(names),
        sentence=sentence,
        phrase="",
    )


def distinct_sql(sql: str, names: tuple[str, ...], columns: tuple[str, ...]) -> str:
    """Return wrap_window's sql selecting only names, DISTINCT, from the
    windowed subquery whose columns are renamed after columns.

    Raises OperatorError if sql is not a wrapped window.
    """
    windowed = quote_identifier(WINDOWED)
    lines = sql.split("\n")
    closing = f") AS {windowed}"
    if lines[0] != "SELECT * FROM (" or closing not in lines:
        raise OperatorError("the window's SQL is not a wrapped window")
    picked = ", ".join(f"{windowed}.{quote_identifier(name)}" for name in names)
    renamed = ", ".join(quote_identifier(column) for column in columns)
    lines[0] = f"SELECT DISTINCT {picked} FROM ("
    lines[lines.index(closing)] = f"{closing} ({renamed})"
    return "\n".join(lines)


def subject_sentence(subject: str, row: str, comparison: str, number: int) -> str:
    """Return "each customer with an order more than 30 days after their
    previous order.": schema words and the parsed number only.

    Raises OperatorError if comparison is not one of the form's.
    """
    words = {sign: text for text, sign in COMPARISON_PHRASES.items()}.get(comparison)
    if words is None:
        raise OperatorError(f"comparison must be one of {sorted(COMPARISON_PHRASES)}")
    one, each = table_names(row)[-1], table_names(subject)[-1]
    article = "an" if one[0] in "aeiou" else "a"
    days = "day" if number == 1 else "days"
    return (
        f"each {each} with {article} {one} {words} {number} {days} after their "
        f"previous {one}."
    )


def _row_table(graph: Graph, request: WindowRequest) -> str:
    """Return the row table the form names after "previous"."""
    kind = request.hint.words[2]
    row = table_named_after(graph, request.question, kind.end)
    if row is None:
        raise OperatorError("the day gap names no row table")
    return row
