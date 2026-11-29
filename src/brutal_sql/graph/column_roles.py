"""Default column roles from SQL types, and parsing of role names.

| Role     | Default from                                                  |
| -------- | ------------------------------------------------------------- |
| key      | primary key and foreign key columns                           |
| measure  | numeric types that are not keys (never an array of them)      |
| date     | date and timestamp types (timestamptz included)               |
| category | every other type: text, varchar, boolean, enums, arrays, json |
| text     | never by default; set in the annotations file for free text   |
|          | (e.g. email, description) or for json columns, which Postgres |
|          | can't group by                                                |
"""

from brutal_sql.graph.entity import ColumnRole
from brutal_sql.graph.errors import GraphError

NUMERIC_TYPES = frozenset(
    {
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
    }
)
DATE_TYPES = frozenset({"DATE", "TIMESTAMP"})
ROLES = {role.value: role for role in ColumnRole}


def default_column_role(data_type: str, is_key: bool) -> ColumnRole:
    """Return the default role of a column of SQL type data_type.

    data_type is the compiled type text, e.g. "NUMERIC(10, 2)",
    "TIMESTAMP(3) WITH TIME ZONE" or "VARCHAR(20)[]". Matching is on whole type
    names, so an enum named date_kind is a category, not a date. Never returns
    text. Raises GraphError for a blank data_type.
    """
    if not isinstance(data_type, str) or not data_type.strip():
        raise GraphError(f"data_type must be a non-blank string, got {data_type!r}")
    if is_key:
        return ColumnRole.KEY
    text = data_type.strip().upper()
    if text.endswith("]"):
        return ColumnRole.CATEGORY
    base = text.split("(")[0].strip()
    if base in NUMERIC_TYPES:
        return ColumnRole.MEASURE
    if base.split()[0] in DATE_TYPES:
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
