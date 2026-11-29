"""One aggregation on top of one join tree: GROUP BY columns, AGG slots, COUNTs.

An AggSlot is a measure column whose function stays a placeholder ({agg1})
until runtime. A CountItem counts a table's rows (COUNT(*)) or the distinct
values of one of its key columns (COUNT(DISTINCT t.key)). Every column must
belong to an output table of the tree (see output_tables): a table inside an
ANTI or SEMI branch only filters rows, so its columns can't be grouped or
aggregated.
"""

import re
from dataclasses import InitVar, dataclass
from typing import NamedTuple

from brutal_sql.graph.entity import ColumnRole, require_text
from brutal_sql.graph.errors import GraphError
from brutal_sql.graph.join_tree import JoinTree
from brutal_sql.graph.output_tables import output_tables
from brutal_sql.graph.schema_graph import Graph

GROUP_ROLES = frozenset({ColumnRole.KEY, ColumnRole.CATEGORY, ColumnRole.DATE})
SLOT_ID = re.compile(r"agg[1-9][0-9]*")


class AggregationShapeError(GraphError):
    """Raised when an aggregation shape or one of its parts is not valid."""


class TableColumn(NamedTuple):
    """A column of a table of the join tree."""

    table: str
    column: str

    def __str__(self) -> str:
        return f"{self.table}.{self.column}"


@dataclass(frozen=True)
class AggSlot:
    """A measure column with a placeholder aggregate function, e.g. {agg1}."""

    slot_id: str
    table: str
    column: str

    def __post_init__(self) -> None:
        if not isinstance(self.slot_id, str) or not SLOT_ID.fullmatch(self.slot_id):
            raise AggregationShapeError(
                f"slot id must look like agg1, agg2, ...; got {self.slot_id!r}"
            )
        require_text(self.table, "table")
        require_text(self.column, "column")

    @property
    def placeholder(self) -> str:
        """The text that stands for the function until runtime, e.g. {agg1}."""
        return "{" + self.slot_id + "}"


@dataclass(frozen=True)
class CountItem:
    """COUNT(*) of a table's rows, or COUNT(DISTINCT table.key_column)."""

    table: str
    key_column: str | None = None

    def __post_init__(self) -> None:
        require_text(self.table, "table")
        if self.key_column is not None:
            require_text(self.key_column, "key_column")

    @property
    def counts_rows(self) -> bool:
        """True for COUNT(*), False for COUNT(DISTINCT ...)."""
        return self.key_column is None


@dataclass(frozen=True)
class AggregationShape:
    """A join tree with its GROUP BY columns, AGG slots and COUNT items.

    The graph is only used to check the shape when it is built; it is not
    kept. Raises AggregationShapeError if the shape is not valid for it.
    """

    tree: JoinTree
    group_columns: tuple[TableColumn, ...]
    agg_slots: tuple[AggSlot, ...]
    count_items: tuple[CountItem, ...]
    graph: InitVar[Graph]

    def __post_init__(self, graph: Graph) -> None:
        object.__setattr__(
            self, "group_columns", tuple(TableColumn(*c) for c in self.group_columns)
        )
        object.__setattr__(self, "agg_slots", tuple(self.agg_slots))
        object.__setattr__(self, "count_items", tuple(self.count_items))
        _require_parts(self)
        outputs = set(output_tables(self.tree))
        for column in self.group_columns:
            _require_role(graph, outputs, column, GROUP_ROLES, "group column")
        for slot in self.agg_slots:
            column = TableColumn(slot.table, slot.column)
            _require_role(graph, outputs, column, {ColumnRole.MEASURE}, "agg slot")
        _check_count_items(graph, outputs, self.count_items)
        _require_no_repeats(self)


def _require_parts(shape: AggregationShape) -> None:
    """Require a JoinTree, the right part types and at least one part."""
    if not isinstance(shape.tree, JoinTree):
        raise AggregationShapeError(f"not a JoinTree: {shape.tree!r}")
    if not all(isinstance(slot, AggSlot) for slot in shape.agg_slots):
        raise AggregationShapeError("agg_slots must all be AggSlot")
    if not all(isinstance(item, CountItem) for item in shape.count_items):
        raise AggregationShapeError("count_items must all be CountItem")
    if not (shape.group_columns or shape.agg_slots or shape.count_items):
        raise AggregationShapeError(
            "an aggregation shape needs at least one group column, agg slot "
            "or count item"
        )


def _require_role(
    graph: Graph,
    outputs: set[str],
    column: TableColumn,
    roles: frozenset[ColumnRole] | set[ColumnRole],
    kind: str,
) -> None:
    """Raise unless column is in an output table and has one of roles."""
    role = _role_of(graph, outputs, column, kind)
    if role not in roles:
        allowed = ", ".join(sorted(r.value for r in roles))
        raise AggregationShapeError(
            f"{kind} {column} has role {role.value if role else None!r}; "
            f"it needs {allowed}"
        )


def _role_of(
    graph: Graph, outputs: set[str], column: TableColumn, kind: str
) -> ColumnRole | None:
    """Return the column's role; raise if its table is not an output table."""
    if column.table not in outputs:
        raise AggregationShapeError(
            f"{kind} {column} is not in an output table of the tree (tables "
            "inside an ANTI or SEMI branch only filter rows)"
        )
    for attribute in graph.get_node(column.table).attributes:
        if attribute.name == column.column:
            return attribute.role
    raise AggregationShapeError(f"{kind} {column} is not a column of {column.table}")


def _check_count_items(
    graph: Graph, outputs: set[str], items: tuple[CountItem, ...]
) -> None:
    """Require each counted table to be an output table, distinct keys keys."""
    for item in items:
        if item.counts_rows:
            if item.table not in outputs:
                raise AggregationShapeError(
                    f"count of {item.table} rows: {item.table} is not an output "
                    "table of the tree"
                )
            continue
        column = TableColumn(item.table, item.key_column or "")
        _require_role(graph, outputs, column, {ColumnRole.KEY}, "distinct count")


def _require_no_repeats(shape: AggregationShape) -> None:
    """Raise if a column, slot id or count item appears twice."""
    columns = [
        *shape.group_columns,
        *(TableColumn(slot.table, slot.column) for slot in shape.agg_slots),
        *(
            TableColumn(item.table, item.key_column)
            for item in shape.count_items
            if item.key_column is not None
        ),
    ]
    for name, values in [
        ("column", [str(column) for column in columns]),
        ("slot id", [slot.slot_id for slot in shape.agg_slots]),
        ("count item", [repr(item) for item in shape.count_items]),
    ]:
        repeated = sorted({value for value in values if values.count(value) > 1})
        if repeated:
            raise AggregationShapeError(f"{name} {repeated[0]} appears twice")
