"""When a WHERE filter on a chosen column must still not be added (ANT-126).

choose_column (where_columns.py) picks the column a value belongs to; these
checks then refuse filters that would answer another question:

* A filter on an aggregate of a candidate with no GROUP BY: HAVING on one
  COUNT over the whole table ("7 orders", "more than 7 orders") says only
  whether the table has that many rows, never which rows.
* A filter on a grouped COUNT when the question names none of its groups:
  "show 7 orders" on orders counted per ordered_at is no "dates with 7
  orders". The group decides between counts of the same noun, as
  where_nouns.resolves_tie does for derived count columns: "customers with
  more than 1 orders" names the customer group, so its count is filtered.
  Words inside the counted noun itself never name a group: the "order" of
  "order items" is not the group "order".
* A year after a bare word ("orders over 2024") on a column the question
  does not name: it may be a year, so it is refused, while "orders with
  total amount over 2024" filters total_amount.
* A bare number with no comparison and no money sign right after a table
  name ("order 10") on a measure the question does not name (ANT-127): it
  names a row, not an amount. "orders worth 7" stays an amount.
"""

import re
from collections.abc import Sequence

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.select_items import COUNT_PREFIX, OutputItem
from brutal_sql.runtime.operators.sql_clauses import has_group_by
from brutal_sql.runtime.operators.where_columns import (
    is_count_item,
    mention_names,
    nearest_mention,
    value_span,
)
from brutal_sql.runtime.operators.where_nouns import (
    FAR,
    KEY_SUFFIX,
    WORD,
    is_money,
    name_pattern,
)
from brutal_sql.runtime.value_comparisons import is_bare_year
from brutal_sql.runtime.value_model import Value, ValueKind
from brutal_sql.sentences.roles import readable_name

WORD_BEFORE = re.compile(r"([^\W\d_]+)\s+$")
"""The word right before a value, only spaces between."""


def may_filter(
    candidate: Candidate,
    item: OutputItem,
    items: Sequence[OutputItem],
    value: Value,
    question: str | None = None,
) -> bool:
    """Return True if value may filter item, the column choose_column chose.

    False for an aggregate of a candidate with no GROUP BY; with the
    question, also for a grouped COUNT whose groups the question does not
    name (names_a_group), and for a year after a bare word or a bare
    number (is_bare_amount) on a column the question does not name
    ("orders over 2024", "order 10").
    """
    if item.is_aggregate and not has_group_by(candidate.sql_template):
        return False
    if question is None:
        return True
    if is_count_aggregate(item) and not names_a_group(question, item, items):
        return False
    if is_bare_year(value) or is_bare_amount(question, item, value, items):
        names = mention_names(item)
        return nearest_mention(question, names, value_span(value)) < FAR
    return True


def is_bare_amount(
    question: str, item: OutputItem, value: Value, items: Sequence[OutputItem] = ()
) -> bool:
    """Return True if value is a number with no comparison and no money
    sign, right after a word of the name of a table of item or items
    ("order" of order_items too), for a plain
    measure column (ANT-127): "order 10" names an order, not a total amount
    of 10, so such a number filters only a column the question names.
    "orders worth 7", "products priced 4", "$7 orders" and "7.50 orders"
    are amounts and stay."""
    if value.kind is not ValueKind.NUMBER or value.comparison is not None:
        return False
    if item.is_aggregate or is_count_item(item) or is_money(question, value):
        return False
    word = WORD_BEFORE.search(question[: value.words.start])
    if word is None:
        return False
    tables = {other.column.table for other in (item, *items)}
    names = {
        singular(part) for table in tables for part in readable_name(table).split()
    }
    return singular(word.group(1)) in names


def is_count_aggregate(item: OutputItem) -> bool:
    """Return True if item is a COUNT aggregate (count_orders of a GROUP BY)."""
    return item.is_aggregate and item.name.startswith(COUNT_PREFIX)


def names_a_group(
    question: str,
    count: OutputItem,
    items: Sequence[OutputItem],
    *,
    by_table: bool = False,
) -> bool:
    """Return True if the question names a group column of the candidate.

    The group columns are its output columns that are no aggregate. A key
    "customer_id" and a table's "id" are named by "customer"; any other
    column by its own words ("ordered at"). Words inside a mention of the
    counted table are skipped. With by_table, a group column is also named
    by its table: customer.name by "customer" (ORDER BY, ANT-127).
    """
    taken = _noun_spans(question, readable_name(count.column.table))
    words = _free_words(question, taken)
    for item in items:
        if item.is_aggregate:
            continue
        names = [group_name(item)]
        if by_table:
            names.append(readable_name(item.column.table))
        if any(name and _is_named(question, name, words, taken) for name in names):
            return True
    return False


def group_name(item: OutputItem) -> str:
    """Return the words that name a group column: "customer" for
    customer_id and for customer.id, "ordered at" for ordered_at."""
    column = item.column.column
    if column == "id":
        return readable_name(item.column.table)
    if column.endswith(KEY_SUFFIX) and column != KEY_SUFFIX:
        return readable_name(column.removesuffix(KEY_SUFFIX))
    return readable_name(column)


def _noun_spans(question: str, noun: str) -> list[tuple[int, int]]:
    """Return the spans of the counted noun, singular or plural."""
    parts = noun.split()
    if not parts:
        return []
    last = re.escape(singular(parts[-1])) + "s?"
    body = r"\s+".join([*(re.escape(part) for part in parts[:-1]), last])
    pattern = re.compile(r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE)
    return [match.span() for match in pattern.finditer(question)]


def _free_words(question: str, taken: Sequence[tuple[int, int]]) -> set[str]:
    """Return the singular lower-case words outside the taken spans."""
    return {
        singular(match.group(0).lower())
        for match in WORD.finditer(question)
        if not _inside(match.span(), taken)
    }


def _is_named(
    question: str, name: str, words: set[str], taken: Sequence[tuple[int, int]]
) -> bool:
    """Return True if name (one or more words) is in the question, outside
    the taken spans; one word may be singular or plural."""
    if " " not in name:
        return singular(name.lower()) in words
    return any(
        not _inside(match.span(), taken)
        for match in name_pattern(name).finditer(question)
    )


def _inside(span: tuple[int, int], taken: Sequence[tuple[int, int]]) -> bool:
    """Return True if span overlaps one of the taken spans."""
    start, end = span
    return any(
        start < other_end and other_start < end for other_start, other_end in taken
    )
