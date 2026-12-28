"""When "the lowest total" or a row-level sort can answer a total (ANT-134).

Two readings of "the product with the lowest total quantity" were wrong:

* a grouped SUM over a LEFT JOINed table ranked lowest (compare_grouped
  MIN, order_limit ASC) passes over the groups with no rows: Lamp, never
  ordered, is in products LEFT JOIN order_items with a NULL total, which
  MIN skips and ASC NULLS LAST puts last, so Notebook was given. A SUM
  grouped by a foreign key column (order_items grouped by product_id)
  has no group at all for Lamp. lowest_total_fits refuses both rather
  than reading NULL as 0: the version must keep meaning "the base's rows
  at its MIN", as the ANT-124 sweep checks. A SUM grouped by a plain
  column of an inner tree (orders JOIN customer by country) still compares
  the groups that have rows (ANT-124), and the highest SUM is not changed;
* a row-level sort or compare on order_items.quantity answers one order
  item, not a total. asks_total_of says the question asks for a total of
  the column: "total quantity", "sum of quantity", "sum of the quantity",
  "quantity sold". A column whose own name holds the word ("total
  amount") is not a total of it. misses_a_total adds the one case where
  the row-level reading is the total after all: the candidate is a plain
  tree of the one table the column belongs to, and the question names
  that table first, so each row is its own group and SUM(column) over it
  is the column ("the order item with the lowest total quantity" is one
  order item, "the product with the lowest total unit price" one
  product).
"""

import re
from collections.abc import Sequence

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Edge, EdgeType, Graph
from brutal_sql.runtime.operators.group_sizes import group_by_items
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.ratio_joins import unquote
from brutal_sql.runtime.operators.select_items import QUALIFIED, OutputItem
from brutal_sql.runtime.operators.sql_clauses import joined_tables, left_joined_tables
from brutal_sql.sentences.roles import readable_name

WORD = re.compile(r"[a-z]+")
SUM_PREFIX = "SUM("
TOTAL_OF = r"\b(?:(?:total|sum\s+of(?:\s+the)?)\s+{words}|{words}\s+sold)\b"
""""total <column words>", "sum of [the] <column words>", "<column words>
sold": "quantity sold" is the quantity added up, not one order item's."""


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


def misses_a_total(
    graph: Graph, candidate: Candidate, item: OutputItem, question: str | None
) -> bool:
    """Return True if the question asks a total of item's column that the
    candidate's rows do not already give (asks_total_of, totals_one_row)."""
    return asks_total_of(question, item) and not totals_one_row(
        graph, candidate, item, question
    )


def totals_one_row(
    graph: Graph, candidate: Candidate, item: OutputItem, question: str | None
) -> bool:
    """Return True if a total of item's column is the column itself.

    That is: the candidate is a plain join tree of the one table the
    column belongs to, so each row is its own group, and the question
    names that table before any other ("the order item with the lowest
    total quantity"). An aggregation candidate, a tree of more than one
    table, or a question naming another table first gives False.
    """
    if question is None or candidate.is_aggregation:
        return False
    if joined_tables(candidate.sql_template) != {item.column.table}:
        return False
    return first_table_named(graph, question) == item.column.table


def first_table_named(graph: Graph, question: str) -> str | None:
    """Return the first real table the question names by all the words of
    its name, the longest name first; None if it names none.

    Singular and plural both count ("customers" names customer). "the
    order item with the lowest total quantity" gives order_items, "the
    order with the lowest total quantity" gives orders.
    """
    words = [singular(word) for word in WORD.findall(question.lower())]
    longest_first = sorted(
        (
            (node.name, _singular_words(node.name))
            for node in graph.nodes
            if node.mirror_of is None and node.derived_from is None
        ),
        key=lambda named: -len(named[1]),
    )
    for start in range(len(words)):
        for table, name in longest_first:
            if words[start : start + len(name)] == name:
                return table
    return None


def _singular_words(table: str) -> list[str]:
    """Return the singular words of a table's readable name, in order."""
    return [singular(word) for word in readable_name(table).lower().split()]


def words_pattern(words: str) -> str:
    """Return a pattern of words, the last one singular or plural:
    "quantity" also matches "quantities", "amount" "amounts"."""
    *first, last = [re.escape(word) for word in words.split()]
    if last.endswith("y"):
        last = f"{last[:-1]}(?:y|ies)"
    else:
        last = f"{last}s?"
    return r"\s+".join([*first, last])


def lowest_total_fits(graph: Graph, candidate: Candidate, item: OutputItem) -> bool:
    """Return False if item is a SUM whose lowest value may miss a group:

    * its table is LEFT JOINed: the group with no row is in the candidate
      with a NULL total, which MIN and ASC NULLS LAST pass over;
    * a GROUP BY item is a foreign key column ("order_items"."product_id"):
      its groups are rows of the referenced table, and one with no summed
      row (a product never ordered) is not in the candidate at all.

    Any other item (COUNT, MAX, MIN, AVG, a row-level column) gives True.
    """
    if not is_sum(item):
        return True
    sql = candidate.sql_template
    if item.column.table in left_joined_tables(sql):
        return False
    return not groups_by_a_key(graph, group_by_items(sql))


def groups_by_a_key(graph: Graph, groups: Sequence[str]) -> bool:
    """Return True if the GROUP BY holds every column of one foreign key
    of its table, so its groups are rows of the referenced table.

    One column of a composite key is not enough: grouping an order item by
    its order id alone when the key is (order_id, line) makes no row of
    the referenced table. A key that is also the table's own primary key
    is left out: its groups are that table's own rows, one each. An item
    that is no table's column is ignored.
    """
    grouped: dict[str, set[str]] = {}
    for group in groups:
        found = QUALIFIED.fullmatch(group)
        if found is not None:
            table = unquote(found.group(1))
            grouped.setdefault(table, set()).add(unquote(found.group(2)))
    return any(
        _is_whole_key(edge, grouped.get(node.name, set()), node.primary_key)
        for node in graph.nodes
        for edge in node.edges
    )


def _is_whole_key(edge: Edge, columns: set[str], primary_key: Sequence[str]) -> bool:
    """Return True if columns hold every source column of a forward edge
    that is not the table's own primary key."""
    if edge.edge_type is not EdgeType.FORWARD:
        return False
    key = set(edge.source_fields)
    return bool(key) and key <= columns and key != set(primary_key)
