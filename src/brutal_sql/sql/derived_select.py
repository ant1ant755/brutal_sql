"""The SELECT that rebuilds a derived node from the table it summarises.

A derived node (graph/derived_source.py) exists only in the graph, so the
join builder writes it as a subquery wherever a table would go:

    SELECT "orders"."customer_id",
    COUNT(DISTINCT "orders"."id") AS "count_orders",
    {agg1}("orders"."total_amount") AS "agg1"
    FROM "joins_shop"."orders" AS "orders"
    WHERE "orders"."customer_id" IS NOT NULL
    GROUP BY "orders"."customer_id"

Rows with a NULL key are left out, so the key behaves as NOT NULL. Each AGG
slot keeps its {aggN} marker, which fill_agg_slots replaces later. The
source table is aliased by its own name; the alias is local to the subquery.

The markers are numbered apart across a tree by build_from_lines
(slot_numbers.py, ANT-117): two derived nodes in one tree get {agg1} and
{agg2}, and an aggregation's own slots come first.
"""

from brutal_sql.graph import DerivedSource
from brutal_sql.sql.identifiers import SqlBuildError, quote_identifier


def build_derived_select(schema: str, source: DerivedSource) -> str:
    """Return the SELECT of a derived node's rows, one row per non-NULL key.

    Raises SqlBuildError if source is not a DerivedSource or schema is not a
    non-empty string.
    """
    if not isinstance(source, DerivedSource):
        raise SqlBuildError(f"not a DerivedSource: {source!r}")
    table = quote_identifier(source.source_table)
    key = _column(source, source.key_column)
    physical = f"{quote_identifier(schema)}.{table}"
    return (
        f"SELECT {', '.join([key, *_aggregate_columns(source)])} "
        f"FROM {physical} AS {table} WHERE {key} IS NOT NULL GROUP BY {key}"
    )


def _aggregate_columns(source: DerivedSource) -> list[str]:
    """Return the COUNT column (if any), then each {aggN}(measure) AS "aggN"."""
    columns = []
    if source.count_column is not None:
        counted = _column(source, source.count_column)
        output = quote_identifier(source.count_output_column)
        columns.append(f"COUNT(DISTINCT {counted}) AS {output}")
    for slot_id, measure in source.agg_slots:
        expression = f"{{{slot_id}}}({_column(source, measure)})"
        columns.append(f"{expression} AS {quote_identifier(slot_id)}")
    return columns


def _column(source: DerivedSource, column: str) -> str:
    """Return "source table"."column"."""
    return f"{quote_identifier(source.source_table)}.{quote_identifier(column)}"
