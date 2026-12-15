"""Checks for the enum labels of a graph attribute (M5.03).

Labels come from the schema catalog only: a Postgres enum type lists its
allowed values. Free-text columns have no labels, and reading distinct
values from table data is out of scope.
"""

from brutal_sql.graph.errors import GraphError


def require_enum_labels(labels: object, owner: str) -> None:
    """Raise GraphError unless labels is a tuple of unique strings.

    owner names the attribute in the message, e.g. "orders.status". An empty
    label is allowed: Postgres accepts ENUM ('', 'a'). Keep in step with
    db.table_metadata._require_enum_labels (raises ValueError).
    """
    if not isinstance(labels, tuple):
        raise GraphError(f"{owner} enum_values must be a tuple, got {labels!r}")
    for label in labels:
        if not isinstance(label, str):
            raise GraphError(f"{owner} enum labels must be strings, got {label!r}")
    if len(set(labels)) != len(labels):
        raise GraphError(f"{owner} enum labels repeat: {labels!r}")


def enum_labels_from_list(value: object, owner: str) -> tuple[str, ...]:
    """Return the labels stored in graph JSON as a tuple; a missing key is ().

    Raises GraphError unless value is None or a list of unique strings.
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        raise GraphError(f"{owner} enum_values must be a list, got {value!r}")
    labels = tuple(value)
    require_enum_labels(labels, owner)
    return labels
