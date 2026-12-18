"""When compare_group's form 1 (a measure against its group's average) fits (M5.10).

The window AVG(measure) OVER (PARTITION BY partition) averages the rows of
the candidate, not of the measure's table. It is the true per-group average
only when the candidate's rows are exactly the rows of that table:

* no outer WHERE or HAVING, and every inner join reached along a NOT NULL
  foreign key (compare_columns.keeps_every_row), so no row is dropped;
* the candidate's own FROM and JOIN lines keep the measure table's rows,
  each exactly once (window_rows.rows_are_table_rows, ANT-120): every JOIN
  is a to-one foreign key of the graph walked from that table, so no row is
  repeated. The graph alone is not enough: "complaints JOIN customer LEFT
  JOIN orders ON orders.customer_id = customer.id" repeats a complaint for
  each order of its customer, though complaints reach orders to-one by
  complaints.order_id.

Otherwise "orders above their customer's average" on orders joined to their
items would weigh an order by its number of items, and the operator does
not apply. Nor does it where it would say nothing: a partition whose groups
hold one row (each row is its own average), or the measure as its own
partition, or a partition that is a measure or a date. Rows whose
partition is NULL are left out (group_value.py). The outer query names the
measure by its column name, so that name must be unique among the output
columns, and no output column may already be called group_avg.
"""

from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.compare_columns import (
    CompareRequest,
    choose_measure,
    keeps_every_row,
)
from brutal_sql.runtime.operators.compare_overall import is_plain_measure
from brutal_sql.runtime.operators.group_sizes import is_one_row_per_group
from brutal_sql.runtime.operators.group_value import GROUP_AVERAGE, GROUP_COLUMN
from brutal_sql.runtime.operators.overall_value import comparable_node
from brutal_sql.runtime.operators.partition_columns import (
    PartitionColumn,
    choose_partition,
)
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.sql_clauses import has_ordering
from brutal_sql.runtime.operators.where import filterable_items
from brutal_sql.runtime.operators.window_rows import rows_are_table_rows

PARTITION_ROLES = (ColumnRole.KEY, ColumnRole.CATEGORY)
"""Groups are made by a key or a category, never by a measure or a date."""


@dataclass(frozen=True)
class GroupCompareRequest:
    """What a compare_group hint asks for, checked against the allowlists.

    function is "AVG" with a partition for form 1; None, with no partition,
    for form 2. column is form 1's optional output column to compare.
    """

    hint: Hint
    comparison: str
    function: str | None
    partition: str | None
    question: str | None
    column: str | None = None


@dataclass(frozen=True)
class GroupAverage:
    """Form 1 chosen for one candidate: its measure, partition and comparison."""

    item: OutputItem
    partition: PartitionColumn
    comparison: str


def choose_group_average(
    graph: Graph, candidate: Candidate, request: GroupCompareRequest
) -> GroupAverage | None:
    """Return form 1 for the candidate, or None if it does not fit."""
    if has_ordering(candidate.sql_template) or request.partition is None:
        return None
    compare = CompareRequest(
        request.hint,
        request.comparison,
        GROUP_AVERAGE,
        request.column,
        request.question,
    )
    item = choose_measure(graph, _group_measures(graph, candidate), compare)
    partition = choose_partition(graph, candidate, request.partition)
    if item is None or partition is None:
        return None
    if not _fits_group_average(graph, candidate, item, partition):
        return None
    return GroupAverage(item, partition, request.comparison)


def _group_measures(graph: Graph, candidate: Candidate) -> list[OutputItem]:
    """Return the plain measures of physical tables a filter may use."""
    return [
        item
        for item in filterable_items(graph, candidate)
        if is_plain_measure(item) and comparable_node(graph, item)
    ]


def _fits_group_average(
    graph: Graph, candidate: Candidate, item: OutputItem, partition: PartitionColumn
) -> bool:
    """Return True if the window over the candidate gives item's group average."""
    if partition.item.role not in PARTITION_ROLES or partition.item.name == item.name:
        return False
    if not rows_match_table(graph, candidate, item.column.table):
        return False
    if is_one_row_per_group(graph, candidate, partition.item):
        return False
    return has_own_name(candidate, item)


def rows_match_table(graph: Graph, candidate: Candidate, table: str) -> bool:
    """Return True if the candidate's rows are exactly the rows of table.

    No row of table is dropped (keeps_every_row) and none is repeated: the
    candidate's own JOIN lines are read, not only the graph
    (rows_are_table_rows), so a JOIN that fans out is refused.
    """
    if not keeps_every_row(graph, candidate, table):
        return False
    return rows_are_table_rows(graph, candidate.sql_template, table)


def has_own_name(candidate: Candidate, item: OutputItem) -> bool:
    """Return True if item's column name names one output column only, and
    no output column is called group_avg already."""
    bare = [column.rsplit(".", 1)[-1] for column in candidate.output_columns]
    return bare.count(item.column.column) == 1 and GROUP_COLUMN not in bare
