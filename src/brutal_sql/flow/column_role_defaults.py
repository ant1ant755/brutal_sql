"""Default role of each column of a table read from the database."""

from brutal_sql.db.table_metadata import ColumnMetadata, TableMetadata
from brutal_sql.graph import ColumnRole
from brutal_sql.graph.column_roles import default_column_role


def key_column_names(table: TableMetadata) -> set[str]:
    """Return the table's primary key and foreign key column names."""
    keys = set(table.primary_key)
    for foreign_key in table.foreign_keys:
        keys.update(foreign_key.column_names)
    return keys


def column_role(table: TableMetadata, column: ColumnMetadata) -> ColumnRole:
    """Return the default role of one column of table."""
    return default_column_role(column.data_type, column.name in key_column_names(table))
