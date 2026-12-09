"""Checks that a graph-only node (mirror or derived) matches its own columns.

EntityNode calls these when it is built. They live here, not in entity.py, so
that module stays small; they import nothing from entity.py, so roles are
compared by their values ("key", "measure"; ColumnRole is a StrEnum).
"""

from collections.abc import Sequence
from typing import Protocol

from brutal_sql.graph.derived_source import DerivedSource
from brutal_sql.graph.errors import GraphError
from brutal_sql.graph.mirror import MirrorSource

KEY_ROLE = "key"
MEASURE_ROLE = "measure"


class NamedColumn(Protocol):
    """Any column with a name and a role (an EntityAttribute)."""

    name: str
    role: object


def check_mirror_of(
    node_name: str, attributes: Sequence[NamedColumn], mirror_of: object
) -> None:
    """Require mirror_of to be None or a MirrorSource matching the attributes."""
    if mirror_of is None:
        return
    if not isinstance(mirror_of, MirrorSource):
        raise GraphError(f"mirror_of must be a MirrorSource, got {mirror_of!r}")
    if mirror_of.mirror_columns != [attribute.name for attribute in attributes]:
        raise GraphError(
            f"mirror {node_name!r} column mapping does not match its attributes"
        )


def check_derived_from(
    node_name: str,
    attributes: Sequence[NamedColumn],
    primary_key: tuple[str, ...],
    is_mirror: bool,
    derived_from: object,
) -> None:
    """Require derived_from to be None or a DerivedSource matching the node.

    The attributes must be the definition's columns in order, the key with
    role key and every other column with role measure; the primary key must
    be the key column alone. A node can't be both a mirror and derived.
    """
    if derived_from is None:
        return
    if not isinstance(derived_from, DerivedSource):
        raise GraphError(f"derived_from must be a DerivedSource, got {derived_from!r}")
    if is_mirror:
        raise GraphError(f"node {node_name!r} cannot be both mirror and derived")
    if [attribute.name for attribute in attributes] != derived_from.column_names:
        raise GraphError(
            f"derived node {node_name!r} attributes do not match its definition"
        )
    _check_derived_roles(node_name, attributes)
    if primary_key != (derived_from.key_column,):
        raise GraphError(
            f"derived node {node_name!r} primary key must be "
            f"({derived_from.key_column!r},), got {primary_key!r}"
        )


def _check_derived_roles(node_name: str, attributes: Sequence[NamedColumn]) -> None:
    """Require role key on the first (key) column and role measure on the rest."""
    for position, attribute in enumerate(attributes):
        expected = KEY_ROLE if position == 0 else MEASURE_ROLE
        if attribute.role != expected:
            raise GraphError(
                f"derived node {node_name!r} column {attribute.name!r} needs role "
                f"{expected!r}, got {attribute.role!r}"
            )
