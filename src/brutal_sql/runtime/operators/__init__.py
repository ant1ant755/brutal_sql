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
from brutal_sql.runtime.operators.select_items import (
    OutputItem,
    output_items,
    split_select_items,
)
from brutal_sql.runtime.operators.sql_clauses import (
    add_condition,
    is_plain_select,
    left_joined_tables,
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
    "OutputItem",
    "WhereFilter",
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
