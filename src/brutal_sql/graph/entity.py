"""Plain data classes for entities (tables), their attributes (columns) and edges."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from brutal_sql.graph.derived_source import DerivedSource
from brutal_sql.graph.errors import (
    AttributeNotFoundError,
    DuplicateEdgeError,
    EdgeNotFoundError,
    GraphError,
)
from brutal_sql.graph.mirror import MirrorSource


def require_text(value: object, field_name: str) -> None:
    """Raise GraphError unless value is a string with non-blank text."""
    if not isinstance(value, str) or not value.strip():
        raise GraphError(f"{field_name} must be a non-blank string, got {value!r}")


class EdgeType(StrEnum):
    """Direction of an edge relative to the foreign key it models."""

    FORWARD = "forward"
    BACKWARD = "backward"


class TableType(StrEnum):
    """Role of a table in the ontology; only entity tables can root a join tree."""

    ENTITY = "entity"
    DIMENSION = "dimension"


class ColumnRole(StrEnum):
    """What a column means for grouping and aggregation."""

    KEY = "key"
    MEASURE = "measure"
    CATEGORY = "category"
    DATE = "date"
    TEXT = "text"


@dataclass(frozen=True)
class EntityAttribute:
    """A column of a table, with a human readable name (e.g. cid -> cookie id).

    role says how the column may be used (see ColumnRole); None means not set.
    """

    name: str
    readable_name: str
    role: ColumnRole | None = None

    def __post_init__(self) -> None:
        require_text(self.name, "name")
        require_text(self.readable_name, "readable_name")
        if self.role is not None and not isinstance(self.role, ColumnRole):
            raise GraphError(
                f"attribute {self.name!r} role must be a ColumnRole, got {self.role!r}"
            )


@dataclass(frozen=True)
class Edge:
    """A directed relationship from columns of one entity to columns of another.

    A forward edge goes from the table holding the foreign key to the table it
    references. A backward edge goes the other way. source_field and
    target_table_field are the first column pair; a composite foreign key keeps
    its other pairs, in key order, in extra_column_pairs.

    edge_id names the foreign key the edge comes from (its constraint name);
    nullable is True when a foreign key column on the referencing table can be
    NULL. The forward and backward edge of one foreign key share both values.
    role_name tells apart two foreign keys between the same tables (e.g.
    "billing", "shipping"); None means the foreign key has no role name.
    """

    source_field: str
    target_table: str
    target_table_field: str
    verb_label: str
    edge_type: EdgeType
    extra_column_pairs: tuple[tuple[str, str], ...] = ()
    edge_id: str | None = None
    nullable: bool = False
    role_name: str | None = None

    def __post_init__(self) -> None:
        require_text(self.source_field, "source_field")
        require_text(self.target_table, "target_table")
        require_text(self.target_table_field, "target_table_field")
        require_text(self.verb_label, "verb_label")
        if not isinstance(self.edge_type, EdgeType):
            raise GraphError(f"edge_type must be an EdgeType, got {self.edge_type!r}")
        _require_column_pairs(self.extra_column_pairs)
        if self.edge_id is not None:
            require_text(self.edge_id, "edge_id")
        if not isinstance(self.nullable, bool):
            raise GraphError(f"nullable must be a bool, got {self.nullable!r}")
        if self.role_name is not None:
            require_text(self.role_name, "role_name")

    @property
    def column_pairs(self) -> tuple[tuple[str, str], ...]:
        """Every (source column, target column) pair, in foreign key order."""
        first = (self.source_field, self.target_table_field)
        return (first, *self.extra_column_pairs)

    @property
    def source_fields(self) -> tuple[str, ...]:
        """Every source column, in foreign key order."""
        return tuple(source for source, _ in self.column_pairs)

    @property
    def target_fields(self) -> tuple[str, ...]:
        """Every target column, in foreign key order."""
        return tuple(target for _, target in self.column_pairs)


def _require_column_pairs(pairs: object) -> None:
    """Raise GraphError unless pairs is a tuple of (source, target) text pairs."""
    if not isinstance(pairs, tuple):
        raise GraphError(f"extra_column_pairs must be a tuple, got {pairs!r}")
    for pair in pairs:
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise GraphError(f"column pair must be a (source, target) tuple: {pair!r}")
        require_text(pair[0], "column pair source")
        require_text(pair[1], "column pair target")


@dataclass
class EntityNode:
    """A table in the schema: its name, its attributes and its outgoing edges.

    mirror_of is set on a mirror node, a graph-only copy of a self-referencing
    table; it says how to rebuild the mirror from the physical table.
    table_type is None until the ontology annotations give the table a type.
    primary_key names the primary key columns, in key order; () when unknown.
    derived_from is set on a derived node, a graph-only summary of one table
    grouped by one of its foreign keys (see derived_node.py).
    """

    name: str
    attributes: list[EntityAttribute]
    edges: list[Edge] = field(default_factory=list)
    mirror_of: MirrorSource | None = None
    table_type: TableType | None = None
    primary_key: tuple[str, ...] = ()
    derived_from: DerivedSource | None = None

    def __post_init__(self) -> None:
        require_text(self.name, "name")
        self._check_attributes()
        self._check_mirror_of()
        self._check_derived_from()
        self._check_primary_key()
        if self.table_type is not None and not isinstance(self.table_type, TableType):
            raise GraphError(f"table_type must be a TableType, got {self.table_type!r}")
        initial_edges = list(self.edges)
        self.attributes = list(self.attributes)
        self.edges = []
        for edge in initial_edges:
            self.add_edge(edge)

    def _check_attributes(self) -> None:
        """Require at least one attribute, all EntityAttribute, with unique names."""
        if not self.attributes:
            raise GraphError(f"entity {self.name!r} needs at least one attribute")
        for attribute in self.attributes:
            if not isinstance(attribute, EntityAttribute):
                raise GraphError(f"not an EntityAttribute: {attribute!r}")
        names = [attribute.name for attribute in self.attributes]
        if len(names) != len(set(names)):
            raise GraphError(f"entity {self.name!r} has duplicate attribute names")

    def _check_primary_key(self) -> None:
        """Require primary_key to name distinct attributes of this entity."""
        self.primary_key = tuple(self.primary_key)
        names = {attribute.name for attribute in self.attributes}
        for column in self.primary_key:
            if column not in names:
                raise GraphError(
                    f"primary key column {column!r} is not an attribute of "
                    f"{self.name!r}"
                )
        if len(set(self.primary_key)) != len(self.primary_key):
            raise GraphError(f"entity {self.name!r} repeats a primary key column")

    def _check_mirror_of(self) -> None:
        """Require mirror_of to be None or a MirrorSource matching the attributes."""
        if self.mirror_of is None:
            return
        if not isinstance(self.mirror_of, MirrorSource):
            raise GraphError(
                f"mirror_of must be a MirrorSource, got {self.mirror_of!r}"
            )
        names = [attribute.name for attribute in self.attributes]
        if self.mirror_of.mirror_columns != names:
            raise GraphError(
                f"mirror {self.name!r} column mapping does not match its attributes"
            )

    def _check_derived_from(self) -> None:
        """Require derived_from to be None or a DerivedSource matching the node."""
        if self.derived_from is None:
            return
        if not isinstance(self.derived_from, DerivedSource):
            raise GraphError(
                f"derived_from must be a DerivedSource, got {self.derived_from!r}"
            )
        if self.mirror_of is not None:
            raise GraphError(f"node {self.name!r} cannot be both mirror and derived")
        names = [attribute.name for attribute in self.attributes]
        if names != self.derived_from.column_names:
            raise GraphError(
                f"derived node {self.name!r} attributes do not match its definition"
            )

    @property
    def is_derived(self) -> bool:
        """True for a graph-only derived node (a keyed summary of one table)."""
        return self.derived_from is not None

    @property
    def is_mirror(self) -> bool:
        """True for a graph-only mirror of a self-referencing table."""
        return self.mirror_of is not None

    def has_attribute(self, attribute_name: str) -> bool:
        """Return True if the entity has an attribute with this name."""
        return any(attribute.name == attribute_name for attribute in self.attributes)

    def add_edge(self, edge: Edge) -> None:
        """Attach an edge that starts at one of this entity's attributes."""
        if not isinstance(edge, Edge):
            raise GraphError(f"not an Edge: {edge!r}")
        for source_field in edge.source_fields:
            if not self.has_attribute(source_field):
                raise AttributeNotFoundError(
                    f"entity {self.name!r} has no attribute {source_field!r}"
                )
        if edge in self.edges:
            raise DuplicateEdgeError(f"entity {self.name!r} already has {edge!r}")
        self.edges.append(edge)

    def remove_edge(self, edge: Edge) -> None:
        """Detach an edge; raise EdgeNotFoundError if it is not attached."""
        if edge not in self.edges:
            raise EdgeNotFoundError(f"entity {self.name!r} has no edge {edge!r}")
        self.edges.remove(edge)

    def find_edge(
        self,
        edge_type: EdgeType,
        source_field: str,
        target_table: str,
        target_table_field: str,
    ) -> Edge:
        """Return the single-column edge joining these columns, whatever its verb."""
        return self.find_edge_along(
            edge_type, target_table, [(source_field, target_table_field)]
        )

    def find_edge_along(
        self,
        edge_type: EdgeType,
        target_table: str,
        column_pairs: Sequence[tuple[str, str]],
    ) -> Edge:
        """Return the edge whose (source, target) column pairs match exactly, in order.

        A prefix of a composite key does not match. Raises EdgeNotFoundError.
        """
        wanted = tuple(tuple(pair) for pair in column_pairs)
        for edge in self.edges:
            if (edge.edge_type, edge.target_table) != (edge_type, target_table):
                continue
            if edge.column_pairs == wanted:
                return edge
        columns = ", ".join(f"{source} -> {target}" for source, target in wanted)
        raise EdgeNotFoundError(
            f"entity {self.name!r} has no {edge_type} edge to {target_table!r} "
            f"on ({columns})"
        )

    def remove_edges_to(self, table_name: str) -> list[Edge]:
        """Detach every edge that points at table_name and return them."""
        removed = [edge for edge in self.edges if edge.target_table == table_name]
        self.edges = [edge for edge in self.edges if edge.target_table != table_name]
        return removed
