"""SQL templates with value slots, and filling them with bound parameters.

build_value_slot_sql writes a value-slot variant (graph/value_filters.py) as
its join tree's SELECT, with each slot's comparison inside the EXISTS of the
SEMI edge to its derived node (pattern 7):

    WHERE EXISTS (SELECT 1 FROM (<orders_by_customer>) AS "orders_by_customer"
      WHERE "orders_by_customer"."customer_id" = "customer"."id"
      AND "orders_by_customer"."count_orders" {op1} {value1})

fill_value_slots checks the operator against the slot's allowed list and the
value against the slot's type. The operator is then written into the SQL
(only an allowed operator can get there); the value never is: {valueN}
becomes the psycopg named parameter %(valueN)s and the value goes in
FilledQuery.parameters. Run it with connection.exec_driver_sql(sql,
parameters). Any other % in the SQL is doubled so the driver reads it as
text. {aggN} markers are left alone for fill_agg_slots, before or after.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from brutal_sql.graph import (
    Graph,
    TableColumn,
    ValueSlot,
    ValueSlotVariant,
    value_slot_columns,
)
from brutal_sql.sql.identifiers import SqlBuildError, quote_identifier
from brutal_sql.sql.join_builder import build_join_sql

MARKER_PATTERN = re.compile(r"\{((?:op|value)[1-9][0-9]*)\}")


@dataclass(frozen=True)
class ValueSlotTemplate:
    """SQL with an {opN} and a {valueN} marker for each value slot, in order."""

    sql: str
    value_slots: tuple[ValueSlot, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.sql, str):
            raise SqlBuildError(f"sql must be a string, got {self.sql!r}")
        object.__setattr__(self, "value_slots", tuple(self.value_slots))
        for slot in self.value_slots:
            if not isinstance(slot, ValueSlot):
                raise SqlBuildError(f"not a ValueSlot: {slot!r}")
        expected = [
            marker
            for slot in self.value_slots
            for marker in (slot.operator_slot_id, slot.slot_id)
        ]
        if MARKER_PATTERN.findall(self.sql) != expected:
            raise SqlBuildError(
                f"the SQL's {{opN}}/{{valueN}} markers do not match the slots "
                f"{expected!r}; a table or column name may contain marker text"
            )


@dataclass(frozen=True)
class FilledQuery:
    """SQL with bound-parameter placeholders, and the values to bind.

    parameters is a plain dict because the driver takes one; treat it as
    read-only.
    """

    sql: str
    parameters: dict[str, object] = field(default_factory=dict)


def build_value_slot_sql(graph: Graph, variant: ValueSlotVariant) -> ValueSlotTemplate:
    """Return the SQL template of a value-slot variant of graph.

    Raises SqlBuildError if variant is not a ValueSlotVariant, if a slot is
    not on a COUNT or AGG column of a derived node reached by an outer SEMI
    edge, or if a name contains marker text; and what build_join_sql raises.
    """
    if not isinstance(variant, ValueSlotVariant):
        raise SqlBuildError(f"not a ValueSlotVariant: {variant!r}")
    allowed = set(value_slot_columns(graph, variant.tree))
    conditions: dict[str, list[str]] = {}
    for slot in variant.value_slots:
        if slot.column not in allowed:
            raise SqlBuildError(
                f"value slot {slot.slot_id} is on {slot.column}, which is not a "
                "COUNT or AGG column of a derived node behind a SEMI edge"
            )
        conditions.setdefault(slot.column.table, []).append(_comparison(slot))
    sql = build_join_sql(graph, variant.tree, exists_conditions=conditions)
    return ValueSlotTemplate(sql, variant.value_slots)


def fill_value_slots(
    template: ValueSlotTemplate, values: Mapping[str, object]
) -> FilledQuery:
    """Return the template's SQL with operators filled and values as parameters.

    values maps each opN to an operator and each valueN to a value, e.g.
    {"op1": ">", "value1": 3}. Error messages never repeat a given operator,
    value or key. Raises SqlBuildError if a slot has no entry,
    values names a slot the template lacks, an operator is not allowed for its
    slot, or a value does not have its slot's type.
    """
    if not isinstance(template, ValueSlotTemplate):
        raise SqlBuildError(f"not a ValueSlotTemplate: {template!r}")
    _require_exact_keys(template, values)
    for slot in template.value_slots:
        _require_operator(slot, values[slot.operator_slot_id])
        _require_value(slot, values[slot.slot_id])
    replacements = {
        slot_id: f"%({slot_id})s" if slot_id.startswith("value") else values[slot_id]
        for slot_id in values
    }
    escaped = template.sql.replace("%", "%%")
    sql = MARKER_PATTERN.sub(lambda match: replacements[match.group(1)], escaped)
    parameters = {slot.slot_id: values[slot.slot_id] for slot in template.value_slots}
    return FilledQuery(sql, parameters)


def _comparison(slot: ValueSlot) -> str:
    """Return "table"."column" {opN} {valueN}."""
    column = _column(slot.column)
    return f"{column} {slot.operator_placeholder} {slot.value_placeholder}"


def _column(column: TableColumn) -> str:
    """Return "table"."column"."""
    return f"{quote_identifier(column.table)}.{quote_identifier(column.column)}"


def _require_exact_keys(
    template: ValueSlotTemplate, values: Mapping[str, object]
) -> None:
    """Raise SqlBuildError unless values has exactly the template's slot ids."""
    if not isinstance(values, Mapping):
        raise SqlBuildError(f"values must be a mapping, got a {type(values).__name__}")
    expected = {
        slot_id
        for slot in template.value_slots
        for slot_id in (slot.operator_slot_id, slot.slot_id)
    }
    missing = sorted(expected - set(values))
    if missing:
        raise SqlBuildError(f"no entry for slot(s) {', '.join(missing)}")
    unknown = set(values) - expected
    if unknown:
        raise SqlBuildError(
            f"values has {len(unknown)} entry(ies) the template lacks; its slots "
            f"are {', '.join(sorted(expected))}"
        )


def _require_operator(slot: ValueSlot, operator: object) -> None:
    """Raise SqlBuildError unless operator is one the slot allows.

    The message lists the allowed operators, never the given text.
    """
    if type(operator) is not str or operator not in slot.operators:
        raise SqlBuildError(
            f"slot {slot.operator_slot_id} operator is not allowed; it must be "
            f"one of {', '.join(slot.operators)}"
        )


def _require_value(slot: ValueSlot, value: object) -> None:
    """Raise SqlBuildError unless value has the slot's type.

    The message names the type, not the value, which may be any user text.
    """
    if not slot.accepts(value):
        raise SqlBuildError(
            f"slot {slot.slot_id} needs a {slot.value_type} value, "
            f"got a {type(value).__name__}"
        )
