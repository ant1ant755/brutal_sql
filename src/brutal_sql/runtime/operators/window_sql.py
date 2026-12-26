"""The SQL of the previous-row and running-total operator (M5.12).

"time since previous order per customer" on a plain SELECT of orders:

    SELECT * FROM (
    SELECT "orders"."id", "orders"."customer_id", "orders"."ordered_at",
    CASE WHEN "orders"."customer_id" IS NOT NULL
    AND "orders"."ordered_at" IS NOT NULL
    THEN (EXTRACT(EPOCH FROM "orders"."ordered_at") - EXTRACT(EPOCH FROM
    LAG("orders"."ordered_at") OVER (PARTITION BY "orders"."customer_id"
    ORDER BY "orders"."ordered_at" ASC NULLS LAST, "orders"."id" ASC)))
    / 86400 END AS "days_since_previous"                    <- one line
    FROM "joins_shop"."orders" AS "orders"
    ) AS "windowed"

The three window values:

* previous on a date: the days since the previous row's date, a number
  (EXTRACT(EPOCH ...) works on date, timestamp and timestamptz); it is
  filtered only through window_day_gap.day_gap_slot (ANT-122);
* previous on a measure: the measure minus the previous row's measure;
* running total: SUM of the measure up to and including the row, with an
  explicit ROWS frame.

Rows are ordered by the date, NULLs last, then by the row table's primary
key, so tied dates always give the same order. A row with a NULL partition
belongs to no group and a row with a NULL date has no place in the order:
both keep their row, with a NULL value. This differs from a bare PARTITION
BY, which would put all NULL keys in one group of their own.

The result is always wrapped, so no later WHERE can change the rows the
window reads; a filter on a running total or a change goes in the outer
query ("WHERE "windowed"."running_total" {op1} {value1}"), through
a value slot with one allowlisted comparison and a bound value. Every
expression is the candidate's own SELECT expression or a quoted primary
key; no text of the question reaches the SQL.
"""

from dataclasses import dataclass

from brutal_sql.graph import TableColumn, ValueSlot, ValueType
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.sql_clauses import (
    has_ordering,
    is_plain_select,
    selects_a_window,
)
from brutal_sql.runtime.value_model import COMPARISONS
from brutal_sql.sql.identifiers import quote_identifier

PREVIOUS = "previous"
RUNNING_TOTAL = "running_total"
KINDS = (PREVIOUS, RUNNING_TOTAL)
DAYS_COLUMN = "days_since_previous"
CHANGE_COLUMN = "change_since_previous"
TOTAL_COLUMN = "running_total"
WINDOW_COLUMNS = (DAYS_COLUMN, CHANGE_COLUMN, TOTAL_COLUMN)
"""The only names the window value ever gets."""
FILTERABLE_COLUMNS = (CHANGE_COLUMN, TOTAL_COLUMN)
"""The window values window_slot may filter: never the date gap, which only
window_day_gap.day_gap_slot filters."""
WINDOWED = "windowed"
SECONDS_PER_DAY = 86400
RUNNING_FRAME = " ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW"


@dataclass(frozen=True)
class WindowSpec:
    """What one window computes, as SQL expressions of the candidate.

    target is the date or measure the value is computed from; order is the
    date the rows are ordered by (the same as target for a date gap);
    partition is None for one window over all rows; keys is the row
    table's primary key, the tie-breaker.
    """

    kind: str
    target: str
    order: str
    partition: str | None
    keys: tuple[str, ...]
    target_is_date: bool

    @property
    def column(self) -> str:
        """Return the name of the window value's output column."""
        if self.kind == RUNNING_TOTAL:
            return TOTAL_COLUMN
        return DAYS_COLUMN if self.target_is_date else CHANGE_COLUMN


def window_value(spec: WindowSpec) -> str:
    """Return the window value of spec, NULL for a row with no group or date.

    Raises OperatorError if the kind is unknown or an expression is blank.
    """
    _require_spec(spec)
    over = _over(spec)
    if spec.kind == RUNNING_TOTAL:
        value = f"SUM({spec.target}) {over}"
    elif spec.target_is_date:
        value = (
            f"(EXTRACT(EPOCH FROM {spec.target}) - EXTRACT(EPOCH FROM "
            f"LAG({spec.target}) {over})) / {SECONDS_PER_DAY}"
        )
    else:
        value = f"{spec.target} - LAG({spec.target}) {over}"
    known = [spec.order] + ([spec.partition] if spec.partition else [])
    condition = " AND ".join(f"{expression} IS NOT NULL" for expression in known)
    return f"CASE WHEN {condition} THEN {value} END"


def _over(spec: WindowSpec) -> str:
    """Return the OVER (...) of spec: partition, order, tie-breaker, frame."""
    partition = f"PARTITION BY {spec.partition} " if spec.partition else ""
    keys = "".join(f", {key} ASC" for key in spec.keys)
    frame = RUNNING_FRAME if spec.kind == RUNNING_TOTAL else ""
    return f"OVER ({partition}ORDER BY {spec.order} ASC NULLS LAST{keys}{frame})"


def _require_spec(spec: object) -> None:
    """Raise OperatorError unless spec is a WindowSpec with usable parts."""
    if not isinstance(spec, WindowSpec) or spec.kind not in KINDS:
        raise OperatorError(f"spec must be a WindowSpec of a kind in {KINDS}")
    expressions = (spec.target, spec.order, *spec.keys)
    if spec.partition is not None:
        expressions += (spec.partition,)
    if not spec.keys or not all(isinstance(e, str) and e.strip() for e in expressions):
        raise OperatorError("window expressions and keys must be non-blank")


def window_slot(number: int, column: str, comparison: str) -> ValueSlot:
    """Return value slot number on "windowed"."<column>" with one comparison.

    Raises OperatorError if column is not one of FILTERABLE_COLUMNS (a date
    gap is never filtered) or comparison is not one of COMPARISONS.
    """
    if column not in FILTERABLE_COLUMNS:
        raise OperatorError(f"column must be one of {FILTERABLE_COLUMNS}")
    if type(comparison) is not str or comparison not in COMPARISONS:
        raise OperatorError(f"comparison must be one of {COMPARISONS}")
    target = TableColumn(WINDOWED, column)
    return ValueSlot(f"value{number}", target, ValueType.NUMBER, (comparison,))


def wrap_window(sql: str, spec: WindowSpec, slot: ValueSlot | None = None) -> str:
    """Return sql with spec's window value added and wrapped, filtered by slot.

    Raises OperatorError if sql is not a plain SELECT with no ordering and
    no window, or slot is not a window_slot of spec's column.
    """
    value = window_value(spec)
    if not is_plain_select(sql) or has_ordering(sql) or selects_a_window(sql):
        raise OperatorError("only a plain SELECT with no ordering or window")
    if slot is not None and slot.column != TableColumn(WINDOWED, spec.column):
        raise OperatorError("slot must be a window_slot of the window's column")
    first_line, rest = (sql.split("\n", 1) + [""])[:2]
    column = quote_identifier(spec.column)
    inner = f"{first_line}, {value} AS {column}" + (f"\n{rest}" if rest else "")
    windowed = quote_identifier(WINDOWED)
    wrapped = f"SELECT * FROM (\n{inner}\n) AS {windowed}"
    if slot is None:
        return wrapped
    condition = f"{slot.operator_placeholder} {slot.value_placeholder}"
    return f"{wrapped}\nWHERE {windowed}.{column} {condition}"
