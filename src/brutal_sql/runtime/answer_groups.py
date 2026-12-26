"""A "per <group>" question is never answered by one ungrouped number (ANT-130).

"latest total amount per customer" asks for a value for each customer. A
version whose SQL computes an aggregate over all rows, with no GROUP BY
and no window (SELECT MAX("orders"."total_amount") ... with nothing
after the joins), gives one number for everyone: it leaves the group the
question names unused. Such a version does not fit the question
(answer_refusal.fits_question), and the refusal says so.

One exception: an average of a column of the table the group names
("average total amount per order", AVG("orders"."total_amount")) is the
average per row of that table, one number by design, so it still fits.

The "per <group>" phrases are the hint rules' own ("per customer", "each
customer", "for every customer": each_words.each_phrases), so they change
with hint_rules.json.
"""

import re

from brutal_sql.runtime.answer import AnswerError
from brutal_sql.runtime.operators.each_words import each_phrases
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.sentences.roles import readable_name

AGGREGATE_CALL = re.compile(r"\b(COUNT|SUM|AVG|MIN|MAX)\(", re.IGNORECASE)
AVERAGE_OF = re.compile(r'\bAVG\("((?:[^"]|"")+)"\.', re.IGNORECASE)
WORD = re.compile(r"[a-z]+")
GROUPING = re.compile(r"^GROUP BY |\bOVER \(", re.MULTILINE)


def per_group_phrases(question: str) -> tuple[str, ...]:
    """Return the "per <group>" phrases of question, in order: "per
    customer" in "latest total amount per customer"; () with none.

    Raises AnswerError if question is not a string.
    """
    if not isinstance(question, str):
        raise AnswerError("question must be a string")
    return tuple(phrase.text for _, phrase in each_phrases(question))


def is_ungrouped_aggregate(version: Version) -> bool:
    """Return True if the version's SQL selects an aggregate on its first
    line and has no GROUP BY line and no window: one row for all rows.

    Raises AnswerError if version is not a Version.
    """
    if not isinstance(version, Version):
        raise AnswerError("is_ungrouped_aggregate needs a Version")
    sql = version.candidate.sql_template
    first_line = sql.split("\n", 1)[0]
    return bool(AGGREGATE_CALL.search(first_line)) and not GROUPING.search(sql)


def drops_grouping(version: Version, phrases: tuple[str, ...]) -> bool:
    """Return True if the question has "per <group>" phrases and the version
    answers it with one ungrouped aggregate that is not an average per row
    of a table a phrase names (averages_per_named_row).

    Raises AnswerError if version is not a Version or phrases is not
    a tuple of strings.
    """
    if not isinstance(phrases, tuple) or not all(
        isinstance(phrase, str) for phrase in phrases
    ):
        raise AnswerError("phrases must be a tuple of strings")
    if not phrases or not is_ungrouped_aggregate(version):
        return False
    return not averages_per_named_row(version.candidate.sql_template, phrases)


def averages_per_named_row(sql: str, phrases: tuple[str, ...]) -> bool:
    """Return True if every aggregate on sql's first line is an AVG of a
    column of a table whose name holds the last word of a phrase:
    AVG("orders"."total_amount") with "per order"."""
    first_line = sql.split("\n", 1)[0]
    calls = AGGREGATE_CALL.findall(first_line)
    tables = [name.replace('""', '"') for name in AVERAGE_OF.findall(first_line)]
    if not calls or len(tables) != len(calls):
        return False
    named = {singular(WORD.findall(phrase.lower())[-1]) for phrase in phrases}
    return all(named & _name_words(table) for table in tables)


def _name_words(table: str) -> set[str]:
    """Return the singular words of a table's name: order_items gives
    "order" and "item"."""
    return {singular(word) for word in readable_name(table).lower().split()}
