"""Value slots: a column compared with a value that the question supplies.

"Customers with more than 3 orders": the 3 and the "more than" come from the
question, so the candidate SQL holds two empty markers, {op1} and {value1},
that runtime fills (M5). A ValueSlot says which column is compared, which
type of value it takes and which operators are allowed:

    "orders_by_customer"."count_orders" {op1} {value1}

The value is always sent to the database as a bound query parameter, never
pasted into the SQL text (sql/value_slot_sql.py). The same model is reused by
the WHERE operator in M5.
"""

import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from brutal_sql.graph.aggregation_shape import TableColumn
from brutal_sql.graph.entity import require_text
from brutal_sql.graph.errors import GraphError

OPERATORS = (">", ">=", "<", "<=", "=", "<>")
VALUE_SLOT_ID = re.compile(r"value([1-9][0-9]*)")


class ValueType(StrEnum):
    """The type of value a slot takes."""

    NUMBER = "number"
    DATE = "date"
    TEXT = "text"


class ValueSlotError(GraphError):
    """Raised when a value slot is not valid."""


@dataclass(frozen=True)
class ValueSlot:
    """A column compared with a runtime value: column {opN} {valueN}.

    slot_id is value1, value2, ...; the matching operator slot is op1, op2, ...
    operators is the allowed subset of OPERATORS, kept in OPERATORS order.
    """

    slot_id: str
    column: TableColumn
    value_type: ValueType = ValueType.NUMBER
    operators: tuple[str, ...] = OPERATORS

    def __post_init__(self) -> None:
        if not isinstance(self.slot_id, str) or not VALUE_SLOT_ID.fullmatch(
            self.slot_id
        ):
            raise ValueSlotError(
                f"slot_id must look like value1, value2, ..., got {self.slot_id!r}"
            )
        _require_column(self.column)
        if not isinstance(self.value_type, ValueType):
            raise ValueSlotError(
                f"value_type must be a ValueType, got {self.value_type!r}"
            )
        object.__setattr__(self, "operators", _checked_operators(self.operators))

    @property
    def number(self) -> int:
        """The slot's number: 1 for value1."""
        return int(VALUE_SLOT_ID.fullmatch(self.slot_id).group(1))

    @property
    def operator_slot_id(self) -> str:
        """The paired operator slot: op1 for value1."""
        return f"op{self.number}"

    @property
    def value_placeholder(self) -> str:
        """The value marker in a SQL template, e.g. {value1}."""
        return f"{{{self.slot_id}}}"

    @property
    def operator_placeholder(self) -> str:
        """The operator marker in a SQL template, e.g. {op1}."""
        return f"{{{self.operator_slot_id}}}"

    def accepts(self, value: object) -> bool:
        """True when value has this slot's type (see is_value_of)."""
        return is_value_of(self.value_type, value)


def is_value_of(value_type: ValueType, value: object) -> bool:
    """True when value fits value_type.

    number: an int, float or Decimal that is finite and not a bool.
    date: a datetime.date that is not a datetime.
    text: a str.
    """
    if value_type is ValueType.NUMBER:
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            return False
        if isinstance(value, Decimal):
            return value.is_finite()
        return isinstance(value, int) or math.isfinite(value)
    if value_type is ValueType.DATE:
        return isinstance(value, date) and not isinstance(value, datetime)
    return isinstance(value, str)


def _require_column(column: object) -> None:
    """Raise ValueSlotError unless column is a TableColumn of non-blank names."""
    if not isinstance(column, TableColumn):
        raise ValueSlotError(f"column must be a TableColumn, got {column!r}")
    try:
        require_text(column.table, "table")
        require_text(column.column, "column")
    except GraphError as error:
        raise ValueSlotError(str(error)) from error


def _checked_operators(operators: object) -> tuple[str, ...]:
    """Return the operators in OPERATORS order; raise if any is unknown or none."""
    if not isinstance(operators, (tuple, list, frozenset, set)) or not operators:
        raise ValueSlotError(
            f"operators must be a non-empty collection, got {operators!r}"
        )
    unknown = [operator for operator in operators if operator not in OPERATORS]
    if unknown:
        raise ValueSlotError(
            f"unknown operator(s) {unknown!r}; allowed: {', '.join(OPERATORS)}"
        )
    return tuple(operator for operator in OPERATORS if operator in operators)
