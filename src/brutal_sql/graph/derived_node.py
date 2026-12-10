"""Build derived nodes and check them against the graph they belong to.

A derived node is an EntityNode whose derived_from holds a DerivedSource: a
summary of one original table grouped by one of its foreign key columns. Its
columns are the key (role key), then COUNT(DISTINCT pk) and AGG slots on the
source's measures (role measure). Rules checked here:

1. The source is an original table: neither a mirror nor a derived node
   (one level only), and the key is a one-column foreign key of it.
2. There are 1 to max_aggs aggregate items; COUNT counts the source's
   one-column primary key (role key), AGG slots sit on measure columns.
3. Rows with a NULL key are left out, so the key behaves as NOT NULL
   (DerivedSource.key_is_not_null).
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

from brutal_sql.graph.derived_source import DerivedSource
from brutal_sql.graph.entity import ColumnRole, EdgeType, EntityAttribute, EntityNode
from brutal_sql.graph.errors import AttributeNotFoundError, GraphError

if TYPE_CHECKING:
    from brutal_sql.graph.schema_graph import Graph


def build_derived_node(
    graph: "Graph",
    source_table: str,
    key_column: str,
    *,
    max_aggs: int,
    count: bool = True,
    agg_columns: Sequence[str] = (),
) -> EntityNode:
    """Return the derived node summarising source_table grouped by key_column.

    count adds COUNT(DISTINCT pk); agg_columns adds one AGG slot per measure.
    The node is not added to the graph. Raises GraphError (or a subclass) if
    any rule above is broken or the items number more than max_aggs.
    """
    _require_max_aggs(max_aggs)
    source = graph.get_node(source_table)
    count_column = _primary_key_column(source) if count else None
    definition = DerivedSource(
        source_table, key_column, count_column, tuple(agg_columns)
    )
    if definition.item_count > max_aggs:
        raise GraphError(
            f"derived node {definition.name!r} has {definition.item_count} "
            f"aggregate items, more than max_aggs={max_aggs}"
        )
    node = EntityNode(
        definition.name,
        _derived_attributes(source, definition),
        derived_from=definition,
        primary_key=(key_column,),
    )
    require_derived_source(graph, node)
    return node


def require_derived_source(graph: "Graph", node: EntityNode) -> None:
    """Raise GraphError unless a derived node's definition fits the graph.

    Does nothing for a node that is not derived.
    """
    definition = node.derived_from
    if definition is None:
        return
    source = graph.get_node(definition.source_table)
    _require_original_table(source)
    _require_foreign_key_column(source, definition.key_column)
    if definition.count_column is not None:
        _require_counted_key(source, definition.count_column)
    for column in definition.agg_columns:
        _require_role(source, column, ColumnRole.MEASURE)


def _require_max_aggs(max_aggs: object) -> None:
    """Raise GraphError unless max_aggs is an int (not a bool) of at least 1."""
    if isinstance(max_aggs, bool) or not isinstance(max_aggs, int) or max_aggs < 1:
        raise GraphError(f"max_aggs must be an integer of at least 1, got {max_aggs!r}")


def _primary_key_column(source: EntityNode) -> str:
    """Return the source's one primary key column; raise GraphError otherwise."""
    if len(source.primary_key) != 1:
        raise GraphError(
            f"cannot count {source.name!r}: it needs a one-column primary key, "
            f"has {source.primary_key!r}"
        )
    return source.primary_key[0]


def _require_original_table(source: EntityNode) -> None:
    """Raise GraphError if the source is a mirror or a derived node."""
    if source.is_derived:
        raise GraphError(
            f"{source.name!r} is a derived node; derived nodes are one level only"
        )
    if source.is_mirror:
        raise GraphError(f"{source.name!r} is a mirror, not an original table")


def _require_foreign_key_column(source: EntityNode, column: str) -> None:
    """Raise GraphError unless column alone is a foreign key of the source.

    A self-referencing foreign key (e.g. employee.manager_id, whose edge goes
    to the mirror node) is accepted here; generate_derived_nodes (ANT-80)
    leaves such keys out.
    """
    _require_column(source, column)
    for edge in source.edges:
        if edge.edge_type is EdgeType.FORWARD and edge.source_fields == (column,):
            return
    raise GraphError(
        f"key {source.name}.{column} is not a one-column foreign key column"
    )


def _require_counted_key(source: EntityNode, column: str) -> None:
    """Raise GraphError unless column is the source's one-column key, role key."""
    if source.primary_key != (column,):
        raise GraphError(
            f"COUNT column {source.name}.{column} is not its one-column primary key"
        )
    _require_role(source, column, ColumnRole.KEY)


def _require_role(source: EntityNode, column: str, role: ColumnRole) -> None:
    """Raise GraphError unless the source's column has the given role."""
    attribute = _require_column(source, column)
    if attribute.role is not role:
        raise GraphError(
            f"{source.name}.{column} has role {attribute.role!r}, needs {role.value!r}"
        )


def _require_column(source: EntityNode, column: str) -> EntityAttribute:
    """Return the source's attribute named column; raise if it has none."""
    for attribute in source.attributes:
        if attribute.name == column:
            return attribute
    raise AttributeNotFoundError(f"entity {source.name!r} has no attribute {column!r}")


def _derived_attributes(
    source: EntityNode, definition: DerivedSource
) -> list[EntityAttribute]:
    """Return the key (role key) then the COUNT and AGG columns (role measure)."""
    key = _require_column(source, definition.key_column)
    attributes = [EntityAttribute(key.name, key.readable_name, ColumnRole.KEY)]
    if definition.count_output_column is not None:
        readable = f"number of {definition.source_table}"
        attributes.append(
            EntityAttribute(
                definition.count_output_column, readable, ColumnRole.MEASURE
            )
        )
    for slot_id, column in definition.agg_slots:
        readable = f"aggregate of {_require_column(source, column).readable_name}"
        attributes.append(EntityAttribute(slot_id, readable, ColumnRole.MEASURE))
    return attributes
