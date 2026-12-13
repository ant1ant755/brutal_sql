"""SQL text built from join trees of the schema graph."""

from brutal_sql.sql.aggregation_builder import (
    AGG_FUNCTIONS,
    build_aggregation_sql,
    fill_agg_slots,
)
from brutal_sql.sql.column_select import build_join_sql_for_columns
from brutal_sql.sql.derived_select import build_derived_select
from brutal_sql.sql.join_builder import (
    SqlBuildError,
    build_from_lines,
    build_join_sql,
    quote_identifier,
)
from brutal_sql.sql.recursive_sql import (
    DEFAULT_MAX_DEPTH,
    MAX_RECURSION_DEPTH,
    build_recursive_sql,
    recursive_output_columns,
)
from brutal_sql.sql.value_slot_sql import (
    FilledQuery,
    ValueSlotTemplate,
    build_value_slot_sql,
    fill_value_slots,
)
from brutal_sql.sql.zero_fill import (
    select_expression,
    zero_fill_guards,
    zero_filled_columns,
    zero_filled_expression,
)

__all__ = [
    "DEFAULT_MAX_DEPTH",
    "MAX_RECURSION_DEPTH",
    "build_recursive_sql",
    "recursive_output_columns",
    "AGG_FUNCTIONS",
    "FilledQuery",
    "SqlBuildError",
    "ValueSlotTemplate",
    "build_aggregation_sql",
    "build_derived_select",
    "build_from_lines",
    "build_join_sql",
    "build_join_sql_for_columns",
    "build_value_slot_sql",
    "fill_agg_slots",
    "fill_value_slots",
    "quote_identifier",
    "select_expression",
    "zero_fill_guards",
    "zero_filled_columns",
    "zero_filled_expression",
]
