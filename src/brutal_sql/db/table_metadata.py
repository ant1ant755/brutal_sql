"""Plain records of a table's columns, keys and indexes, as read from Postgres."""

from dataclasses import dataclass


def _require_name(value: object, field_name: str) -> None:
    """Raise ValueError unless value is a string with non-blank text."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-blank string, got {value!r}")


def _require_enum_labels(labels: object, column_name: str) -> None:
    """Raise ValueError unless labels is a tuple of unique strings.

    An empty label is allowed: Postgres accepts ENUM ('', 'a').
    Keep in step with graph.enum_labels.require_enum_labels (raises GraphError).
    """
    if not isinstance(labels, tuple) or not all(
        isinstance(label, str) for label in labels
    ):
        raise ValueError(
            f"column {column_name!r} enum_values must be a tuple of strings, "
            f"got {labels!r}"
        )
    if len(set(labels)) != len(labels):
        raise ValueError(f"column {column_name!r} enum labels repeat: {labels!r}")


@dataclass(frozen=True)
class ColumnMetadata:
    """A column: name, SQL type, nullability, optional comment and enum labels.

    enum_values holds the labels of an enum-typed column in their schema
    order, read from the catalog. Every other column, including free-text
    category columns, has (): values are never read from table data.
    """

    name: str
    data_type: str
    nullable: bool = True
    comment: str | None = None
    enum_values: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_name(self.name, "column name")
        _require_name(self.data_type, "data_type")
        _require_enum_labels(self.enum_values, self.name)


@dataclass(frozen=True)
class IndexMetadata:
    """An index: its name, the columns or expressions it covers, and uniqueness."""

    name: str
    column_names: tuple[str, ...]
    unique: bool = False

    def __post_init__(self) -> None:
        _require_name(self.name, "index name")
        if not self.column_names:
            raise ValueError(f"index {self.name!r} needs at least one column")


@dataclass(frozen=True)
class ForeignKeyMetadata:
    """A foreign key from column_names to referred_column_names of another table."""

    column_names: tuple[str, ...]
    referred_schema: str
    referred_table: str
    referred_column_names: tuple[str, ...]
    name: str | None = None

    def __post_init__(self) -> None:
        _require_name(self.referred_schema, "referred_schema")
        _require_name(self.referred_table, "referred_table")
        if not self.column_names:
            raise ValueError("foreign key needs at least one column")
        if len(self.column_names) != len(self.referred_column_names):
            raise ValueError("foreign key column counts do not match")

    @property
    def is_composite(self) -> bool:
        """True when the key spans more than one column."""
        return len(self.column_names) > 1


@dataclass(frozen=True)
class TableMetadata:
    """A table with its columns, primary key, indexes and foreign keys."""

    name: str
    columns: tuple[ColumnMetadata, ...]
    primary_key: tuple[str, ...] = ()
    indexes: tuple[IndexMetadata, ...] = ()
    foreign_keys: tuple[ForeignKeyMetadata, ...] = ()
    comment: str | None = None

    def __post_init__(self) -> None:
        _require_name(self.name, "table name")
        if not self.columns:
            raise ValueError(f"table {self.name!r} needs at least one column")
