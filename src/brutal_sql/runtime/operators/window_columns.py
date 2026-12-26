"""Which columns the window operator uses, and when it is right (M5.12).

A window over the candidate's rows gives the previous row or the running
total of the right rows only when those rows are exactly the rows of one
table, the row table: nothing filtered out (no WHERE, semi- or anti-join),
nothing repeated (every joined table reached to-one from it). The row
table's primary key then names each row once and breaks ties in the order.
Otherwise the operator does not apply. This is read from the candidate's
own JOIN lines (window_rows.rows_are_table_rows), not from the graph alone.

* The target: for "previous" with time words ("time since previous order")
  or no measure named, the date itself, as a gap in days; otherwise the
  measure the question names (in full, or by a word only it has). An
  unnamed measure is never guessed, so "running total per customer" does
  not apply.
* The row table: the measure's table, or for a date gap the table named
  after "previous / since last", else the date's table. A table named after
  those words must be the row table: "time since previous complaint" never
  measures orders. A content word there that names no table ("previous
  holiday") means it does not apply (ANT-122); a connector or the hint's
  partition words ("previous for each customer") do not.
* The order column: a date of the output, on the row table for a date gap.
  For a measure, any table's date (order items by their order's date), but
  of two unnamed dates the row table's own wins. The date the question
  names nearest the hint, else the only one; two unnamed dates otherwise
  do not apply, and neither does a candidate with no date.
* The partition: optional, from the "per / each" word; a key or category
  output column, not on the nullable side of a LEFT JOIN, not the target or
  the order column, and never groups of one row.

Columns on the nullable side of a LEFT JOIN, aggregates and columns of
mirror or derived nodes are never the target or the order column.
"""

from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, EntityNode, Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.compare_columns import CompareRequest, choose_measure
from brutal_sql.runtime.operators.compare_overall import can_compare
from brutal_sql.runtime.operators.group_sizes import is_one_row_per_group
from brutal_sql.runtime.operators.order_columns import nearest_item
from brutal_sql.runtime.operators.overall_value import comparable_node
from brutal_sql.runtime.operators.partition_columns import (
    PartitionColumn,
    choose_partition,
)
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.sql_clauses import (
    has_ordering,
    left_joined_tables,
    selects_a_window,
)
from brutal_sql.runtime.operators.where import filterable_items
from brutal_sql.runtime.operators.window_rows import rows_are_table_rows
from brutal_sql.runtime.operators.window_sql import PREVIOUS, WindowSpec
from brutal_sql.runtime.operators.window_words import (
    blank_words,
    content_word_follows,
    kind_words,
    measure_by_one_word,
    names_a_measure,
    speaks_of_time,
    table_named_after,
)
from brutal_sql.runtime.value_model import Value
from brutal_sql.sql.identifiers import quote_identifier

PARTITION_ROLES = (ColumnRole.KEY, ColumnRole.CATEGORY)
"""Groups are made by a key or a category, never by a measure or a date."""


@dataclass(frozen=True)
class WindowRequest:
    """What a window hint asks for, checked: kind, partition word, question."""

    hint: Hint
    kind: str
    partition: str | None
    question: str
    value: Value | None = None
    day_gap: Value | None = None


@dataclass(frozen=True)
class WindowChoice:
    """The window chosen for one candidate."""

    kind: str
    target: OutputItem
    order: OutputItem
    partition: PartitionColumn | None
    row_table: str
    keys: tuple[str, ...]

    @property
    def spec(self) -> WindowSpec:
        """Return the SQL parts of this window."""
        partition = self.partition.item.expression if self.partition else None
        return WindowSpec(
            self.kind,
            self.target.expression,
            self.order.expression,
            partition,
            self.keys,
            self.target.role is ColumnRole.DATE,
        )


def _can_window(candidate: Candidate) -> bool:
    """Return True for a plain, unordered, window-free, non-aggregation SELECT
    with no open value slot."""
    sql = candidate.sql_template
    return (
        can_compare(candidate) and not has_ordering(sql) and not selects_a_window(sql)
    )


def choose_window(
    graph: Graph, candidate: Candidate, request: WindowRequest
) -> WindowChoice | None:
    """Return the window for the candidate, or None if it does not apply."""
    if not _can_window(candidate):
        return None
    items = _usable_items(graph, candidate)
    gap = _is_date_gap(graph, request)
    measure = None if gap else _choose_window_measure(graph, items, request)
    if measure is None and not gap:
        return None
    row_table = _choose_row_table(graph, request, measure, items)
    sql = candidate.sql_template
    if row_table is None or not rows_are_table_rows(graph, sql, row_table):
        return None
    order = _choose_window_order(items, request, row_table, measure)
    keys = _row_keys(graph, row_table)
    if order is None or keys is None:
        return None
    target = order if measure is None else measure
    partition = _choose_window_partition(graph, candidate, request, (target, order))
    if partition is False or not _has_free_name(candidate, target, request.kind):
        return None
    return WindowChoice(request.kind, target, order, partition, row_table, keys)


def _usable_items(graph: Graph, candidate: Candidate) -> list[OutputItem]:
    """Return the plain output columns of physical tables a window may read."""
    return [
        item
        for item in filterable_items(graph, candidate)
        if not item.is_aggregate and comparable_node(graph, item) is not None
    ]


def _choose_window_measure(
    graph: Graph, items: list[OutputItem], request: WindowRequest
) -> OutputItem | None:
    """Return the measure the question names, or None if it names none."""
    measures = [item for item in items if item.role is ColumnRole.MEASURE]
    text = blank_words(request.question, request.hint.words)
    compare = CompareRequest(request.hint, ">", "SUM", None, text)
    found = choose_measure(graph, measures, compare)
    return found or measure_by_one_word(graph, measures, text)


def _is_date_gap(graph: Graph, request: WindowRequest) -> bool:
    """Return True if a "previous" asks for the time between rows: it speaks
    of time, or names no graph measure ("time since previous order")."""
    if request.kind != PREVIOUS:
        return False
    if speaks_of_time(request.question, request.hint):
        return True
    return not names_a_measure(graph, blank_words(request.question, request.hint.words))


def _choose_row_table(
    graph: Graph,
    request: WindowRequest,
    measure: OutputItem | None,
    items: list[OutputItem],
) -> str | None:
    """Return the row table, or None if the named table does not fit it."""
    kind = kind_words(request.hint)
    named = None
    if kind is not None:
        named = table_named_after(graph, request.question, kind.end)
        text = blank_words(request.question, request.hint.words)
        after = content_word_follows(text, kind.end)
        if named is None and after and request.kind == PREVIOUS:
            return None
    if measure is not None:
        table = measure.column.table
        return table if named in (None, table) else None
    if named is not None:
        return named
    dates = {item.column.table for item in items if item.role is ColumnRole.DATE}
    return dates.pop() if len(dates) == 1 else _named_date_table(items, request)


def _named_date_table(items: list[OutputItem], request: WindowRequest) -> str | None:
    """Return the table of the date the question names nearest the hint."""
    order = _choose_order(items, request, None)
    return order.column.table if order is not None else None


def _choose_window_order(
    items: list[OutputItem],
    request: WindowRequest,
    row_table: str,
    measure: OutputItem | None,
) -> OutputItem | None:
    """Return the date to order by: on the row table for a date gap; for a
    measure, the date named or the only date, else the row table's own."""
    own = _choose_order(items, request, row_table)
    if measure is None:
        return own
    return _choose_order(items, request, None) or own


def _choose_order(
    items: list[OutputItem], request: WindowRequest, table: str | None
) -> OutputItem | None:
    """Return the date to order by: the one named nearest the hint, else the
    only one. table, when given, keeps only that table's dates."""
    dates = [
        item
        for item in items
        if item.role is ColumnRole.DATE and table in (None, item.column.table)
    ]
    named = nearest_item(dates, request.hint.words, request.question, True)
    if named is not None:
        return named
    return dates[0] if len(dates) == 1 else None


def _row_keys(graph: Graph, table: str) -> tuple[str, ...] | None:
    """Return the quoted primary key columns of table, None without one."""
    node: EntityNode | None = next((n for n in graph.nodes if n.name == table), None)
    if node is None or node.mirror_of is not None or node.derived_from is not None:
        return None
    if not node.primary_key:
        return None
    alias = quote_identifier(table)
    return tuple(f"{alias}.{quote_identifier(key)}" for key in node.primary_key)


def _choose_window_partition(
    graph: Graph,
    candidate: Candidate,
    request: WindowRequest,
    used: tuple[OutputItem, ...],
) -> PartitionColumn | None | bool:
    """Return the partition column, None for no partition word, or False if
    the word names no column that fits."""
    if request.partition is None:
        return None
    partition = choose_partition(graph, candidate, request.partition)
    if partition is None or partition.item.role not in PARTITION_ROLES:
        return False
    item = partition.item
    if item.name in {used_item.name for used_item in used}:
        return False
    if item.column.table in left_joined_tables(candidate.sql_template):
        return False
    if is_one_row_per_group(graph, candidate, item):
        return False
    return partition


def _has_free_name(candidate: Candidate, target: OutputItem, kind: str) -> bool:
    """Return True if no output column already has the window column's name."""
    is_date = target.role is ColumnRole.DATE
    spec = WindowSpec(kind, "t", "t", None, ("k",), is_date)
    bare = {column.rsplit(".", 1)[-1] for column in candidate.output_columns}
    return spec.column not in bare
