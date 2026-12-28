"""A counted question is answered by groups that are its subject's rows (ANT-134).

count_wording reads "the order with the most order items" as "the order
with the highest number of order items", so retrieval and re-scoring find
the grouped counts. A count grouped by another column than a row of the
subject answers another question: "order items, number of order items, by
ordered at" lists dates, not orders. groups_other_rows says the version
does that: it is an aggregation whose GROUP BY is missing, or holds an item
that is not a column of the subject table (count_wording.counted_subject),
or a date or measure column of it. A key or category column of the
subject ("customer"."name", "customer"."id") is kept.
"""

from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.runtime.answer import AnswerError
from brutal_sql.runtime.operators.group_sizes import group_by_items
from brutal_sql.runtime.operators.ratio_joins import unquote
from brutal_sql.runtime.operators.select_items import QUALIFIED
from brutal_sql.runtime.pipeline_model import Version

NOT_A_ROW = (ColumnRole.DATE, ColumnRole.MEASURE)
"""Roles of a column whose groups are not rows of its table."""


def groups_other_rows(version: Version, subject: str | None, graph: Graph) -> bool:
    """Return True if version answers a counted question on subject with
    groups that are not subject's rows; False when subject is None or the
    version is no aggregation. Raises AnswerError if version is not a
    Version, subject not a string or None, or graph not a Graph."""
    if not isinstance(version, Version) or not isinstance(graph, Graph):
        raise AnswerError("groups_other_rows needs a Version and a Graph")
    if subject is not None and not isinstance(subject, str):
        raise AnswerError("subject must be a table name or None")
    if subject is None or not version.candidate.is_aggregation:
        return False
    grouped = _grouped_columns(version.candidate.sql_template)
    if grouped is None:
        return True
    roles = _roles(graph, subject)
    return any(
        table != subject or column not in roles or roles[column] in NOT_A_ROW
        for table, column in grouped
    )


def _grouped_columns(sql: str) -> list[tuple[str, str]] | None:
    """Return the (table, column) of each GROUP BY item of sql; None when
    there is no GROUP BY or an item is no table's column."""
    found = [QUALIFIED.fullmatch(item) for item in group_by_items(sql)]
    if not found or any(match is None for match in found):
        return None
    return [
        (unquote(match.group(1)), unquote(match.group(2)))
        for match in found
        if match is not None
    ]


def _roles(graph: Graph, table: str) -> dict[str, ColumnRole | None]:
    """Return each column of table with its role."""
    return {
        attribute.name: attribute.role
        for node in graph.nodes
        if node.name == table
        for attribute in node.attributes
    }
