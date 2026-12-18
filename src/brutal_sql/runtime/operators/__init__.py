"""The runtime operators that rewrite a candidate (M5.05 on)."""

from brutal_sql.runtime.operators.agg_choice import (
    AggHintWord,
    SlotChoice,
    SlotOption,
    agg_hint_words,
    choose_functions,
    expanded_choice,
    is_superlative,
)
from brutal_sql.runtime.operators.agg_fill import AggFillOperator, AggFillVersion
from brutal_sql.runtime.operators.agg_slots import (
    AggSlotColumn,
    agg_slot_columns,
    rename_aggregates,
)
from brutal_sql.runtime.operators.compare_columns import (
    CompareRequest,
    choose_measure,
    keeps_every_row,
)
from brutal_sql.runtime.operators.compare_group import (
    ColumnComparison,
    CompareGroupOperator,
)
from brutal_sql.runtime.operators.compare_group_rules import (
    GroupAverage,
    GroupCompareRequest,
)
from brutal_sql.runtime.operators.compare_overall import (
    CompareOverall,
    CompareOverallOperator,
    compare_phrase,
)
from brutal_sql.runtime.operators.group_columns import ColumnPair, choose_column_pair
from brutal_sql.runtime.operators.group_value import (
    average_within_groups,
    column_hint,
    possessive_group_hint,
)
from brutal_sql.runtime.operators.order_columns import (
    choose_sort_item,
    is_date_wording,
)
from brutal_sql.runtime.operators.order_limit import (
    OrderLimit,
    OrderLimitOperator,
    OrderRequest,
    order_phrase,
)
from brutal_sql.runtime.operators.overall_value import (
    allowed_pair,
    comparable_node,
    extreme_hint,
    overall_subquery,
)
from brutal_sql.runtime.operators.partition_columns import (
    PartitionColumn,
    choose_partition,
)
from brutal_sql.runtime.operators.ranking_sql import (
    rank_function,
    rank_slot,
    rank_within_groups,
)
from brutal_sql.runtime.operators.ratio import (
    Ratio,
    RatioOperator,
    RatioRequest,
    ratio_phrase,
)
from brutal_sql.runtime.operators.ratio_forms import (
    PartOfWhole,
    ShareOfTotal,
    choose_part_of_whole,
    choose_share,
)
from brutal_sql.runtime.operators.ratio_sql import (
    percent_hint,
    ratio_expression,
    wants_percent,
)
from brutal_sql.runtime.operators.select_items import (
    OutputItem,
    output_items,
    split_select_items,
)
from brutal_sql.runtime.operators.sql_clauses import (
    add_condition,
    add_order_limit,
    has_ordering,
    is_plain_select,
    left_joined_tables,
    require_direction,
    require_row_count,
)
from brutal_sql.runtime.operators.top_n_per_group import (
    GroupRequest,
    TopNPerGroup,
    TopNPerGroupOperator,
    group_phrase,
)
from brutal_sql.runtime.operators.union import (
    UnionOperator,
    union_pairs,
    union_sentence,
)
from brutal_sql.runtime.operators.union_shape import UnionShape, union_shape
from brutal_sql.runtime.operators.union_words import (
    is_negated,
    named_tables,
    question_parts,
)
from brutal_sql.runtime.operators.where import WhereOperator
from brutal_sql.runtime.operators.where_binding import bind_open_slot, has_open_slot
from brutal_sql.runtime.operators.where_columns import (
    choose_column,
    fits,
    mention_spans,
    named_elsewhere,
)
from brutal_sql.runtime.operators.where_filter import WhereFilter
from brutal_sql.runtime.operators.window import (
    WindowOperator,
    read_window_request,
    window_phrase,
)
from brutal_sql.runtime.operators.window_columns import (
    WindowChoice,
    WindowRequest,
    choose_window,
)
from brutal_sql.runtime.operators.window_filter import is_window_filter
from brutal_sql.runtime.operators.window_sql import (
    WindowSpec,
    window_slot,
    window_value,
    wrap_window,
)
from brutal_sql.runtime.operators.window_words import possessive_window_hint

__all__ = [
    "AggFillOperator",
    "AggFillVersion",
    "AggHintWord",
    "AggSlotColumn",
    "SlotChoice",
    "SlotOption",
    "expanded_choice",
    "is_superlative",
    "agg_hint_words",
    "agg_slot_columns",
    "choose_functions",
    "rename_aggregates",
    "ColumnComparison",
    "ColumnPair",
    "CompareGroupOperator",
    "GroupAverage",
    "GroupCompareRequest",
    "average_within_groups",
    "choose_column_pair",
    "column_hint",
    "possessive_group_hint",
    "CompareOverall",
    "CompareOverallOperator",
    "CompareRequest",
    "choose_measure",
    "compare_phrase",
    "keeps_every_row",
    "OrderLimit",
    "OrderLimitOperator",
    "OrderRequest",
    "OutputItem",
    "GroupRequest",
    "PartitionColumn",
    "TopNPerGroup",
    "TopNPerGroupOperator",
    "choose_partition",
    "group_phrase",
    "rank_function",
    "rank_slot",
    "rank_within_groups",
    "add_order_limit",
    "choose_sort_item",
    "has_ordering",
    "is_date_wording",
    "order_phrase",
    "allowed_pair",
    "comparable_node",
    "extreme_hint",
    "overall_subquery",
    "require_direction",
    "require_row_count",
    "PartOfWhole",
    "Ratio",
    "RatioOperator",
    "RatioRequest",
    "ShareOfTotal",
    "choose_part_of_whole",
    "choose_share",
    "percent_hint",
    "ratio_expression",
    "ratio_phrase",
    "wants_percent",
    "UnionOperator",
    "UnionShape",
    "is_negated",
    "named_tables",
    "question_parts",
    "union_pairs",
    "union_sentence",
    "union_shape",
    "WhereFilter",
    "WindowChoice",
    "WindowOperator",
    "WindowRequest",
    "WindowSpec",
    "choose_window",
    "is_window_filter",
    "possessive_window_hint",
    "read_window_request",
    "window_phrase",
    "window_slot",
    "window_value",
    "wrap_window",
    "WhereOperator",
    "add_condition",
    "bind_open_slot",
    "choose_column",
    "fits",
    "has_open_slot",
    "is_plain_select",
    "left_joined_tables",
    "mention_spans",
    "named_elsewhere",
    "output_items",
    "split_select_items",
]
