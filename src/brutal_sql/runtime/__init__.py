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
]
