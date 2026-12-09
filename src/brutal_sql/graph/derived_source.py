"""Derived node definitions: a keyed summary of one table, kept only in the graph.

A derived node summarises one original table grouped by one of its foreign
key columns (the key), e.g. orders_by_customer(customer_id, count_orders,
agg1) from orders GROUP BY customer_id. Like a mirror table it exists only in
the graph: DerivedSource records the source table, the key and the aggregate
items, and the SQL builder writes it as a subquery. Nothing is created in the
database.

This module holds only the definition, so entity.py can import it; the checks
against the graph live in derived_node.py.
"""

from dataclasses import dataclass

from brutal_sql.graph.errors import GraphError

ID_SUFFIX = "_id"


def _require_text(value: object, field_name: str) -> None:
    """Raise GraphError unless value is a string with non-blank text."""
    if not isinstance(value, str) or not value.strip():
        raise GraphError(f"{field_name} must be a non-blank string, got {value!r}")


@dataclass(frozen=True)
class DerivedSource:
    """How to rebuild a derived node from the original table it summarises.

    count_column is the source's primary key column counted with
    COUNT(DISTINCT ...), or None for no COUNT item. agg_columns are the
    source's measure columns, each with a placeholder aggregate slot (agg1,
    agg2, ... in this order). Rows whose key is NULL are left out
    (WHERE key IS NOT NULL), so the key behaves as NOT NULL.
    """

    source_table: str
    key_column: str
    count_column: str | None = None
    agg_columns: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_text(self.source_table, "source_table")
        _require_text(self.key_column, "key_column")
        if self.count_column is not None:
            _require_text(self.count_column, "count_column")
        self._check_agg_columns()
        if self.item_count == 0:
            raise GraphError(
                f"derived node of {self.source_table!r} needs at least one "
                "aggregate item"
            )
        if len(set(self.column_names)) != len(self.column_names):
            raise GraphError(f"derived node {self.name!r} repeats a column name")

    def _check_agg_columns(self) -> None:
        """Require a tuple of distinct non-blank column names."""
        if not isinstance(self.agg_columns, tuple):
            raise GraphError(f"agg_columns must be a tuple, got {self.agg_columns!r}")
        for column in self.agg_columns:
            _require_text(column, "agg column")
        if len(set(self.agg_columns)) != len(self.agg_columns):
            raise GraphError("agg_columns repeats a column")

    @property
    def item_count(self) -> int:
        """Number of aggregate items: the COUNT (if any) plus the AGG slots."""
        return len(self.agg_columns) + (self.count_column is not None)

    @property
    def count_output_column(self) -> str | None:
        """Name of the COUNT column, e.g. count_orders; None without a COUNT."""
        if self.count_column is None:
            return None
        return f"count_{self.source_table}"

    @property
    def agg_slots(self) -> tuple[tuple[str, str], ...]:
        """Each (slot id, measure column) pair, e.g. (("agg1", "total_amount"),)."""
        return tuple(
            (f"agg{number}", column)
            for number, column in enumerate(self.agg_columns, start=1)
        )

    @property
    def column_names(self) -> list[str]:
        """The derived node's columns: key, COUNT column, then agg1, agg2, ..."""
        count = [] if self.count_output_column is None else [self.count_output_column]
        return [self.key_column, *count, *(slot for slot, _ in self.agg_slots)]

    @property
    def name(self) -> str:
        """Generated name, e.g. orders_by_customer or orders_by_customer__total_amount.

        One COUNT item alone gives no suffix; any other item set adds each item
        after "__": "count" for the COUNT, then the AGG measure columns.
        """
        key = self.key_column
        if key.endswith(ID_SUFFIX) and len(key) > len(ID_SUFFIX):
            key = key[: -len(ID_SUFFIX)]
        base = f"{self.source_table}_by_{key}"
        if not self.agg_columns:
            return base
        count = [] if self.count_column is None else ["count"]
        return "__".join([base, *count, *self.agg_columns])

    @property
    def key_is_not_null(self) -> bool:
        """Always True: rows with a NULL key are left out of the summary."""
        return True
