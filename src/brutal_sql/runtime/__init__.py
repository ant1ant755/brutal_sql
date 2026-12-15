"""Runtime operators: refine a retrieved candidate for one question (M5)."""

from brutal_sql.runtime.hint_rules import (
    HINT_OPERATORS,
    HintRule,
    HintRuleError,
    compile_phrase,
    load_hint_rules,
    parse_hint_rules,
)
from brutal_sql.runtime.hints import Hint, MatchedWords, read_hints
from brutal_sql.runtime.identity import IdentityOperator
from brutal_sql.runtime.operator import (
    OPERATOR_NAME,
    VARIANT,
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    extend_sentence,
    require_operator_input,
    require_operator_name,
)
from brutal_sql.runtime.registry import OperatorRegistry
from brutal_sql.runtime.value_comparisons import pair_comparisons
from brutal_sql.runtime.value_dates import find_dates
from brutal_sql.runtime.value_enums import enum_label_columns, find_enum_values
from brutal_sql.runtime.value_model import DateRange, Value, ValueKind
from brutal_sql.runtime.value_numbers import find_numbers
from brutal_sql.runtime.values import extract_values

__all__ = [
    "HINT_OPERATORS",
    "Hint",
    "HintRule",
    "HintRuleError",
    "MatchedWords",
    "compile_phrase",
    "load_hint_rules",
    "parse_hint_rules",
    "read_hints",
    "IdentityOperator",
    "OPERATOR_NAME",
    "Operator",
    "OperatorError",
    "OperatorParameters",
    "OperatorRegistry",
    "Rewrite",
    "VARIANT",
    "extend_sentence",
    "require_operator_input",
    "require_operator_name",
    "DateRange",
    "Value",
    "ValueKind",
    "enum_label_columns",
    "extract_values",
    "find_dates",
    "find_enum_values",
    "find_numbers",
    "pair_comparisons",
]
