"""Default column roles from SQL types, and parsing of role names.

| Role     | Default from                                                 |
| -------- | ------------------------------------------------------------ |
| key      | primary key and foreign key columns                          |
| measure  | numeric types that are not keys                              |
| category | text, varchar, char, boolean, and other (e.g. enum) types   |
| date     | date, timestamp, timestamptz                                 |
| text     | types that can't be grouped or aggregated (json, bytea, xml, |
|          | arrays, tsvector); free-text columns are set in annotations  |
"""

from brutal_sql.graph.entity import ColumnRole
from brutal_sql.graph.errors import GraphError

NUMERIC_TYPES = (
    "SMALLINT",
    "INTEGER",
    "INT",
    "BIGINT",
    "NUMERIC",
    "DECIMAL",
    "REAL",
    "DOUBLE PRECISION",
    "FLOAT",
    "MONEY",
    "SMALLSERIAL",
    "SERIAL",
    "BIGSERIAL",
)
DATE_TYPES = ("DATE", "TIMESTAMP")
UNGROUPABLE_TYPES = ("JSON", "JSONB", "BYTEA", "XML", "TSVECTOR", "TSQUERY")
ROLES = {role.value: role for role in ColumnRole}


def default_column_role(data_type: str, is_key: bool) -> ColumnRole:
    """Return the default role of a column of SQL type data_type.

    data_type is the compiled type text, e.g. "NUMERIC(10, 2)" or
    "TIMESTAMP WITH TIME ZONE". Raises GraphError for a blank data_type.
    """
    if not isinstance(data_type, str) or not data_type.strip():
        raise GraphError(f"data_type must be a non-blank string, got {data_type!r}")
    if is_key:
        return ColumnRole.KEY
    base = data_type.strip().upper().split("(")[0].strip()
    if base.endswith("[]") or base in UNGROUPABLE_TYPES:
        return ColumnRole.TEXT
    if base in NUMERIC_TYPES:
        return ColumnRole.MEASURE
    if base.startswith(DATE_TYPES):
        return ColumnRole.DATE
    return ColumnRole.CATEGORY


def parse_column_role(value: object, column: str) -> ColumnRole:
    """Return the ColumnRole named value; raise GraphError naming column if unknown."""
    role = ROLES.get(value) if isinstance(value, str) else None
    if role is None:
        raise GraphError(
            f"column {column!r} has invalid role {value!r}; "
            f"expected one of {sorted(ROLES)}"
        )
    return role
