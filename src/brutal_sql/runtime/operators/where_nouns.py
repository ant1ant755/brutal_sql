"""Which count column a counted noun names, and whom it counts for (ANT-123).

A count column of a derived node (orders_by_customer.count_orders) counts
its noun ("orders") per group ("customer", from the node's key). WHERE
reads the noun around a value in three tight forms only:

* right after the value, with only spaces or one filler word between:
  "more than 1 orders", "more than 1 total orders", "more than 1 placed
  orders" (COUNT_FILLERS; "more than 3 big orders" is not one);
* right before the value, after the group and "with" or "whose" (and an
  optional "is" / "are"): "customers with orders more than 1", "customers
  whose orders are more than 1". "orders more than 3" and "total amount of
  orders over 100" are not, since no group says whose orders they are;
* a tie: when two count columns with the same noun are equally near the
  value ("orders with more than 1 order items" names order_items_by_order
  and order_items_by_product alike), the question resolves it only by
  naming exactly one of their groups. The noun's own words never name a
  group: the "order" of "order items" is not the group "order".
"""

import re
from collections.abc import Sequence
from decimal import Decimal

from brutal_sql.graph import ColumnRole, Graph, TableColumn
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.select_items import COUNT_PREFIX
from brutal_sql.runtime.value_model import Value, ValueKind
from brutal_sql.sentences.roles import readable_name

FAR = 10**9
"""The distance of a column the question does not name."""
COUNT_FILLERS = ("total", "placed")
"""Words that may stand between a value and its counted noun."""
COUNT_GAP = re.compile(r"\s*|\s+(?:" + "|".join(COUNT_FILLERS) + r")\s+", re.IGNORECASE)
KEY_SUFFIX = "_id"
CURRENCY_BEFORE = re.compile(r"[$€£]\s*$")
CURRENCY_AFTER = re.compile(
    r"\s*(?:dollars?|usd|euros?|eur|pounds?|gbp)(?!\w)", re.IGNORECASE
)
"""A currency word right after a number: "100 dollars", "7 EUR"."""
WORD = re.compile(r"[^\W\d_]+")


def counted_noun(column: str) -> str | None:
    """Return the counted noun of a count column, or None for other columns.

    count_order_items gives "order items"; total_amount and a bare "count_"
    give None.
    """
    counted = column.removeprefix(COUNT_PREFIX)
    if counted == column or not counted:
        return None
    return readable_name(counted)


def name_pattern(name: str) -> re.Pattern[str]:
    """Return a whole-word, case-insensitive pattern for a column's name."""
    parts = [re.escape(part) for part in name.split()]
    return re.compile(r"(?<!\w)" + r"[\s_]+".join(parts) + r"(?!\w)", re.IGNORECASE)


def counted_noun_distance(question: str, column: str, words: MatchedWords) -> int:
    """Return the gap to the column's counted noun right after the value, or FAR.

    Only spaces, or spaces around one of COUNT_FILLERS, may come between
    the value and the noun: "more than 1 complaints" gives 1 for
    count_complaints, "more than 1 total orders" 7 for count_orders, and
    "over 100 and complaints" FAR. A column that is not a count column
    gives FAR.
    """
    noun = counted_noun(column)
    if noun is None:
        return FAR
    gaps = [
        match.start() - words.end
        for match in name_pattern(noun).finditer(question)
        if match.start() >= words.end
        and COUNT_GAP.fullmatch(question[words.end : match.start()])
    ]
    return min(gaps, default=FAR)


def group_word(graph: Graph, table: str) -> str | None:
    """Return the word for the group a derived count node counts per, or None.

    orders_by_customer (key customer_id) gives "customer". The key is the
    node's DerivedSource key, else its first key column ending in "_id"; a
    node that is not in graph, or has no such key, gives None.
    """
    for node in graph.nodes:
        if node.name != table:
            continue
        if node.derived_from is not None:
            return _key_word(node.derived_from.key_column)
        keys = [
            attribute.name
            for attribute in node.attributes
            if attribute.role is ColumnRole.KEY and attribute.name.endswith(KEY_SUFFIX)
        ]
        return _key_word(keys[0]) if keys else None
    return None


def _key_word(key: str) -> str | None:
    """Return "customer" for "customer_id"; None for a key with no name."""
    word = readable_name(key.removesuffix(KEY_SUFFIX))
    return singular(word) if word else None


def group_frame_gap(
    question: str, graph: Graph | None, column: TableColumn, words: MatchedWords
) -> int:
    """Return the gap from "<group> with|whose <noun> [is|are]" to the value.

    "customers with orders more than 1" gives 1 for
    orders_by_customer.count_orders. Without graph, a group or a count
    column, or when the words do not end right before the value, FAR.
    """
    noun = counted_noun(column.column)
    group = group_word(graph, column.table) if graph is not None else None
    if noun is None or group is None:
        return FAR
    frame = re.compile(
        r"(?<!\w)"
        + re.escape(group)
        + r"s?\s+(?:with|whose)\s+(?P<noun>"
        + name_pattern(noun).pattern.removeprefix(r"(?<!\w)")
        + r")(?:\s+(?:is|are))?\s+$",
        re.IGNORECASE,
    )
    match = frame.search(question[: words.start])
    return FAR if match is None else words.start - match.end("noun")


def resolves_tie(
    question: str, graph: Graph, chosen: TableColumn, tied: Sequence[TableColumn]
) -> bool:
    """Return True if the question names chosen's group and no tied one's.

    A word inside a mention of the counted noun does not count. A tied
    column with the same group, or with no group, is never resolved.
    """
    noun = counted_noun(chosen.column)
    taken = [] if noun is None else _spans(name_pattern(noun), question)
    named = _named_words(question, taken)
    chosen_group = group_word(graph, chosen.table)
    if chosen_group is None or chosen_group not in named:
        return False
    groups = [group_word(graph, column.table) for column in tied]
    return all(
        group is not None and group != chosen_group and group not in named
        for group in groups
    )


def _spans(pattern: re.Pattern[str], question: str) -> list[tuple[int, int]]:
    """Return the (start, end) of every match of pattern."""
    return [match.span() for match in pattern.finditer(question)]


def _named_words(question: str, taken: Sequence[tuple[int, int]]) -> set[str]:
    """Return the singular words of question outside the taken spans."""
    return {
        singular(match.group(0))
        for match in WORD.finditer(question)
        if not any(start < match.end() and match.start() < end for start, end in taken)
    }


def is_money(question: str | None, value: Value) -> bool:
    """Return True if a number reads as money, which never counts rows: a
    decimal ("7.50"), a currency sign right before it ("$100"), or a
    currency word right after it ("100 dollars")."""
    if value.kind is not ValueKind.NUMBER:
        return False
    if isinstance(value.value, Decimal):
        return True
    if question is None:
        return False
    before, after = question[: value.words.start], question[value.words.end :]
    return bool(CURRENCY_BEFORE.search(before) or CURRENCY_AFTER.match(after))


def counts_a_table(question: str, graph: Graph, words: MatchedWords) -> bool:
    """Return True if a table of graph is named right after the value, as a
    counted noun is: "more than 1 total orders" counts orders, so the value
    is no amount of any other column. Only spaces, or one of COUNT_FILLERS,
    may come between."""
    return any(
        match.start() >= words.end
        and COUNT_GAP.fullmatch(question[words.end : match.start()])
        for node in graph.nodes
        for match in _table_pattern(node.name).finditer(question)
    )


def _table_pattern(table: str) -> re.Pattern[str]:
    """Return a whole-word pattern for a table's name, singular or plural."""
    parts = readable_name(table).split()
    if not parts:
        return re.compile(r"(?!)")
    last = re.escape(singular(parts[-1])) + "s?"
    body = r"[\s_]+".join([*(re.escape(part) for part in parts[:-1]), last])
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE)
