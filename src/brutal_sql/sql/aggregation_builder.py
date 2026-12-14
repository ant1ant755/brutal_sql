"""Turn an AggregationShape into a SQL template with named AGG slots.

The template is real SQL except for each AGG slot's function name, which
stays as {aggN} until the question picks it at runtime:

    SELECT "customer"."country", {agg1}("orders"."total_amount") AS "agg1",
    COUNT(DISTINCT "orders"."id") AS "count_orders"
    FROM ... JOIN ... GROUP BY "customer"."country"

FROM, JOIN and EXISTS come from the join builder, so the joins are the same
as the plain join tree's. GROUP BY is left out when there is no group column,
which gives a single total row.

On a tree with a derived node joined by LEFT (pattern 6 over pattern 8), an
AGG slot on that node's COUNT aggregates the zero-filled value (zero_fill.py):

    {agg1}(COALESCE("orders_by_customer"."count_orders", 0)) AS "agg1"

so AVG counts a customer with no orders as 0. Over the raw NULL every
aggregate would skip that customer and give the INNER tree's answer. INNER
trees, group columns and count items are unchanged.

A derived node's own AGG slots are numbered after the shape's slots
(slot_numbers.py, ANT-117), so the template lists every slot once.

fill_agg_slots puts SUM, AVG, MIN or MAX in every slot and accepts nothing
else.
"""

import re
from collections.abc import Mapping

from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    CountItem,
    Graph,
    TableColumn,
)
from brutal_sql.sql.join_builder import (
    SqlBuildError,
    build_from_lines,
    quote_identifier,
)
from brutal_sql.sql.zero_fill import (
    ZeroFillGuards,
    zero_fill_guards,
    zero_filled_expression,
)

AGG_FUNCTIONS = frozenset({"SUM", "AVG", "MIN", "MAX"})
_CANONICAL_FUNCTIONS = {name: name for name in AGG_FUNCTIONS}
SLOT_PATTERN = re.compile(r"\{(agg[1-9][0-9]*)\}")


def build_aggregation_sql(graph: Graph, shape: AggregationShape) -> str:
    """Return the SQL template for an aggregation shape of graph.

    An AGG slot on a LEFT-joined derived COUNT aggregates its zero-filled
    value (module docstring).

    The AGG slots of the tree's derived nodes are numbered after the
    shape's own slots: with agg1 on the shape, a summary's slot is {agg2}
    (sql/slot_numbers.py), so every slot is filled on its own.

    Raises SqlBuildError if shape is not an AggregationShape, or if a table or
    column name itself looks like a slot ({aggN}), and what the join builder
    raises for its tree.
    """
    if not isinstance(shape, AggregationShape):
        raise SqlBuildError(f"not an AggregationShape: {shape!r}")
    guards = zero_fill_guards(graph, shape.tree)
    groups = [_column(column) for column in shape.group_columns]
    selected = [
        *groups,
        *(_slot_expression(slot, guards) for slot in shape.agg_slots),
        *(_count_expression(item) for item in shape.count_items),
    ]
    from_lines = build_from_lines(graph, shape.tree, first_slot=_first_free(shape))
    lines = ["SELECT " + ", ".join(selected), *from_lines]
    if groups:
        lines.append("GROUP BY " + ", ".join(groups))
    template = "\n".join(lines)
    _require_only_slot_markers(template, shape, len(lines[0]))
    return template


def _first_free(shape: AggregationShape) -> int:
    """Return the first slot number after the shape's own slots."""
    return max((int(slot.slot_id[3:]) for slot in shape.agg_slots), default=0) + 1


def _require_only_slot_markers(
    template: str, shape: AggregationShape, select_length: int
) -> None:
    """Raise SqlBuildError if a name in the SELECT line contains {aggN} text.

    The FROM lines are checked by build_from_lines.
    """
    select = template[:select_length]
    if SLOT_PATTERN.findall(select) != [slot.slot_id for slot in shape.agg_slots]:
        raise SqlBuildError("a table or column name contains slot text like {agg1}")


def fill_agg_slots(template: str, functions: Mapping[str, str]) -> str:
    """Return template with each {aggN} replaced by its function from functions.

    Raises SqlBuildError if a slot in the template has no function, a function
    is not SUM, AVG, MIN or MAX, or functions names a slot the template lacks.
    """
    slots = set(SLOT_PATTERN.findall(template))
    missing = sorted(slots - set(functions))
    if missing:
        raise SqlBuildError(f"no function for slot(s) {', '.join(missing)}")
    unknown = sorted(set(functions) - slots)
    if unknown:
        raise SqlBuildError(f"template has no slot(s) {', '.join(unknown)}")
    for slot, function in functions.items():
        if type(function) is not str or function not in AGG_FUNCTIONS:
            raise SqlBuildError(
                f"slot {slot} function must be one of SUM, AVG, MIN, MAX, "
                f"got {function!r}"
            )
    return SLOT_PATTERN.sub(
        lambda match: _CANONICAL_FUNCTIONS[functions[match.group(1)]], template
    )


def _column(column: TableColumn) -> str:
    """Return "table"."column"."""
    return f"{quote_identifier(column.table)}.{quote_identifier(column.column)}"


def _slot_expression(slot: AggSlot, guards: ZeroFillGuards) -> str:
    """Return {aggN}("table"."column") AS "aggN", zero-filled if in guards."""
    column = zero_filled_expression(TableColumn(slot.table, slot.column), guards)
    return f"{slot.placeholder}({column}) AS {quote_identifier(slot.slot_id)}"


def _count_expression(item: CountItem) -> str:
    """Return COUNT(DISTINCT key) AS "count_t", or COUNT(*) AS "count_t_rows"."""
    if item.counts_rows:
        return f"COUNT(*) AS {quote_identifier(f'count_{item.table}_rows')}"
    key = _column(TableColumn(item.table, item.key_column))
    return f"COUNT(DISTINCT {key}) AS {quote_identifier(f'count_{item.table}')}"
