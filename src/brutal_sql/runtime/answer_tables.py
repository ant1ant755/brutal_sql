"""A version may only be chosen when the question names the tables its
[NOT] EXISTS filters on (ANT-126).

A semi- or anti-join keeps only the rows that have (or lack) a row in
another table: "orders who contains order items". Re-scoring can still pick
it for a question that never mentions that table, since "whose" reads much
like "who contains":

    "orders whose total amount is not more than 7"
    -> orders WHERE EXISTS (order_items ...) AND total_amount <= 7   (wrong)

So a version whose SQL has [NOT] EXISTS over a table is chosen only when
the question names that table: a word of its name that no outer table of
the SQL has ("item" of order_items under orders), singular or plural, or
with "ed" ("products never ordered" names order_items under products).
named_versions keeps those versions, best first, so the next best version
answers instead.
"""

import re
from collections.abc import Sequence

from brutal_sql.runtime.answer import ScoredVersion
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.sql_clauses import joined_tables
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.runtime.value_negations import WORD, is_table_word
from brutal_sql.sentences.roles import readable_name

EXISTS_FROM = re.compile(r"EXISTS \(SELECT 1 FROM (.*)$")
TABLE_NAME = re.compile(r'"(?:[^"]|"")+"\."((?:[^"]|"")+)" AS ')


def exists_tables(sql: str) -> set[str]:
    """Return the tables read inside the [NOT] EXISTS subqueries of sql.

    Raises TypeError if sql is not a string.
    """
    if not isinstance(sql, str):
        raise TypeError(f"sql must be a string, got {type(sql).__name__}")
    return {
        name.replace('""', '"')
        for line in sql.split("\n")
        for found in EXISTS_FROM.finditer(line)
        for name in TABLE_NAME.findall(found.group(1))
    }


def names_its_exists_tables(version: Version, question: str) -> bool:
    """Return True if the question names every table the version's SQL
    reads in a [NOT] EXISTS, by a word its outer tables do not share.

    A table whose words all belong to the outer tables cannot be told apart
    and counts as named.
    """
    sql = version.candidate.sql_template
    outer = _words_of(joined_tables(sql))
    words = WORD.findall(question)
    for table in exists_tables(sql):
        own = frozenset(_words_of({table}) - outer)
        if own and not any(is_table_word(word, own) for word in words):
            return False
    return True


def named_versions(
    scored: Sequence[ScoredVersion], question: str
) -> list[ScoredVersion]:
    """Return the scored versions whose [NOT] EXISTS tables the question
    names (names_its_exists_tables), in the given order."""
    return [
        entry for entry in scored if names_its_exists_tables(entry.version, question)
    ]


def _words_of(tables: set[str]) -> set[str]:
    """Return the singular words of the tables' names."""
    return {singular(part) for table in tables for part in readable_name(table).split()}
