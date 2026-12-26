"""When "the lowest total" or a row-level sort can answer a total (ANT-134).

Two readings of "the product with the lowest total quantity" were wrong:

* a grouped SUM over a LEFT JOINed table ranked lowest (compare_grouped
  MIN, order_limit ASC) passes over the groups with no rows: Lamp, never
  ordered, is in products LEFT JOIN order_items with a NULL total, which
  MIN skips and ASC NULLS LAST puts last, so Notebook was given.
  lowest_total_fits refuses that reading rather than reading NULL as 0:
  the version must keep meaning "the base's rows at its MIN", as the
  ANT-124 sweep checks. A SUM over an inner tree still compares the groups
  that have rows (ANT-124), and the highest SUM is not changed;
* a row-level sort or compare on order_items.quantity answers one order
  item, not a total. asks_total_of says the question asks for a total of
  the column: "total quantity", "sum of quantity", "sum of the quantity".
  A column whose own name holds the word ("total amount") is not a total
  of it.
"""

import re

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.sql_clauses import left_joined_tables

SUM_PREFIX = "SUM("
TOTAL_OF = r"\b(?:total|sum\s+of(?:\s+the)?)\s+{words}\b"
""""total <column words>" or "sum of [the] <column words>"."""


def is_sum(item: OutputItem) -> bool:
    """Return True if item is a SUM output of an aggregation candidate."""
    return item.is_aggregate and item.expression.startswith(SUM_PREFIX)


def asks_total_of(question: str | None, item: OutputItem) -> bool:
    """Return True if the question asks for a total of item's column.

    That is "total <words>" or "sum of [the] <words>", item's words as a
    whole, case and a plural "s" aside. None or an aggregate item gives
    False: only a row-level column can be read instead of its total.
    """
    if question is None or item.is_aggregate or not item.words:
        return False
    pattern = TOTAL_OF.format(words=words_pattern(item.words))
    return re.search(pattern, question, re.IGNORECASE) is not None


def words_pattern(words: str) -> str:
    """Return a pattern of words, the last one singular or plural:
    "quantity" also matches "quantities", "amount" "amounts"."""
    *first, last = [re.escape(word) for word in words.split()]
    if last.endswith("y"):
        last = f"{last[:-1]}(?:y|ies)"
    else:
        last = f"{last}s?"
    return r"\s+".join([*first, last])


def lowest_total_fits(candidate: Candidate, item: OutputItem) -> bool:
    """Return False if item is a SUM over a LEFT JOINed table: the group
    with no row is in the candidate with a NULL total, which MIN and ASC
    NULLS LAST pass over. Any other item gives True."""
    if not is_sum(item):
        return True
    return item.column.table not in left_joined_tables(candidate.sql_template)
