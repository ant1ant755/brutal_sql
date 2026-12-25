"""The aggregation part of the "Join trees" page.

After the join trees, the page checks the M2.09 size estimate for the chosen
max_groupby and max_aggs and shows its error when the run is too big.
Otherwise it shows the M2.10 count report with the estimate and a join tree
selector with no default. Once a tree is chosen, its shapes are listed by
number of group columns, each with its SQL template, and one shape can be
run with one function in every slot, showing its first 20 rows. The run
goes through generated_sql.preview_rows, as the least-privilege reader
(ANT-109). Errors name a database only by host, port and name; driver text
is masked.

query_rows is the old admin-connection preview. No page calls it any more;
it is kept only for its own tests (ANT-78) until they are retired.
"""

import logging
from typing import Any

import streamlit as st
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from brutal_sql.db.credential_masking import mask_credentials
from brutal_sql.db.environment import connection_settings_from_environment
from brutal_sql.errors import ProcessingError
from brutal_sql.flow import (
    MAX_CANDIDATES,
    CandidateLimitError,
    NamedShape,
    check_candidate_limit,
    count_aggregation_shapes,
    generate_aggregation_shapes,
    tree_key_text,
)
from brutal_sql.graph import Graph, JoinTree
from brutal_sql.sql import AGG_FUNCTIONS, build_aggregation_sql, fill_agg_slots
from brutal_sql.ui.generated_sql import preview_rows, records_of

logger = logging.getLogger(__name__)

MAX_CAP, DEFAULT_CAP, ROW_LIMIT = 3, 1, 20
CANDIDATE_LIMIT = MAX_CANDIDATES
Rows = tuple[list[str], list[tuple[Any, ...]]]


def read_caps() -> tuple[int, int]:
    """Draw the max_groupby and max_aggs inputs and return their values."""
    groupby = st.number_input(
        "max_groupby", 0, MAX_CAP, DEFAULT_CAP, key="agg_max_groupby"
    )
    aggs = st.number_input("max_aggs", 0, MAX_CAP, DEFAULT_CAP, key="agg_max_aggs")
    return int(groupby), int(aggs)


def show_aggregation(
    graph: Graph, schema: str, max_tables: int, caps: tuple[int, int]
) -> None:
    """Show the aggregation report, the tree selector and the chosen shapes."""
    st.header("Aggregation shapes")
    trees = checked_trees(graph, max_tables, caps)
    if trees is None:
        return
    show_report(graph, max_tables, caps)
    tree = choose_tree(trees)
    if tree is None:
        return
    shapes = generate_aggregation_shapes(graph, tree, *caps)
    show_shapes(graph, shapes)
    if shapes:
        run_controls(graph, schema, shapes)


def checked_trees(
    graph: Graph, max_tables: int, caps: tuple[int, int]
) -> list[JoinTree] | None:
    """Return the run's trees, or show the M2.09 error and return None."""
    try:
        return check_candidate_limit(graph, max_tables, *caps, CANDIDATE_LIMIT)
    except CandidateLimitError as error:
        logger.warning("Join trees page: aggregation run too big: %s", error)
        st.error(str(error))
        return None


def show_report(graph: Graph, max_tables: int, caps: tuple[int, int]) -> None:
    """Show the M2.10 count report with the M2.09 estimate."""
    rows = count_aggregation_shapes(graph, max_tables, *caps)
    st.metric("Total aggregation shapes", sum(row.shapes for row in rows))
    st.table(
        [
            {
                "n": row.tables,
                "Shapes": row.shapes,
                "GROUP BY": row.with_group_by,
                "AGG slots": row.with_agg_slots,
                "COUNT": row.with_count,
                "Estimate": row.estimate,
            }
            for row in rows
        ]
    )


def choose_tree(trees: list[JoinTree]) -> JoinTree | None:
    """Draw the tree selector (no default) and return the chosen tree."""
    labels = [f"{tree_key_text(tree)} (root {tree.root})" for tree in trees]
    chosen = st.selectbox(
        "Join tree for aggregation shapes",
        range(len(trees)),
        index=None,
        format_func=labels.__getitem__,
        placeholder="Choose a join tree",
        key="agg_tree",
    )
    return None if chosen is None else trees[chosen]


def show_shapes(graph: Graph, shapes: list[NamedShape]) -> None:
    """Show the shapes grouped by number of group columns, with SQL templates."""
    st.metric("Shapes of this tree", len(shapes))
    by_groups: dict[int, list[NamedShape]] = {}
    for named in shapes:
        by_groups.setdefault(len(named.shape.group_columns), []).append(named)
    for size, group in sorted(by_groups.items()):
        with st.expander(
            f"{plural(size, 'group column')}: {plural(len(group), 'shape')}"
        ):
            for named in group:
                st.caption(named.shape_id)
                st.code(build_aggregation_sql(graph, named.shape), language="sql")


def plural(count: int, noun: str) -> str:
    """Return e.g. "1 shape" or "2 shapes"."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def run_controls(graph: Graph, schema: str, shapes: list[NamedShape]) -> None:
    """Draw the run controls; on "Run query" show the shape's first rows."""
    ids = [named.shape_id for named in shapes]
    chosen = st.selectbox(
        "Shape to run",
        range(len(ids)),
        format_func=ids.__getitem__,
        key="agg_run_shape",
    )
    function = st.selectbox(
        "Function for every slot", sorted(AGG_FUNCTIONS), key="agg_function"
    )
    if not st.button("Run query", key="agg_run"):
        return
    shape = shapes[chosen].shape
    sql = fill_agg_slots(
        build_aggregation_sql(graph, shape),
        {slot.slot_id: function for slot in shape.agg_slots},
    )
    show_rows(preview_rows(schema, sql))


def show_rows(result: Rows | None) -> None:
    """Show the rows as a table, keeping columns that share a name."""
    if result is None:
        return
    columns, rows = result
    st.dataframe(records_of(columns, rows))


FIRST_ROWS = "SELECT * FROM ({sql}) AS q ORDER BY 1 LIMIT :row_limit"
"""How query_rows wraps one SELECT; the bound limit forces one statement."""


def query_rows(schema: str, sql: str) -> Rows | None:
    """Return the first ROW_LIMIT rows of one SELECT; on failure show an error.

    Not used by any page: generated SQL runs as the reader (preview_rows).

    sql is wrapped as FIRST_ROWS and run with the limit as a bound
    parameter, so psycopg uses the extended query protocol and Postgres runs
    exactly one statement: a string holding several (e.g. "...; COMMIT;
    INSERT ...") is refused before any of it runs. As a second guard it runs
    in a read-only transaction, which is rolled back when the connection
    closes. Errors are masked and name the database only by host, port and
    name.
    """
    try:
        settings = connection_settings_from_environment(schema)
    except ProcessingError as error:
        logger.warning("Join trees page: no settings to run a query: %s", error)
        st.error(str(error))
        return None
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            wrapped = text(FIRST_ROWS.format(sql=sql))
            result = connection.execute(wrapped, {"row_limit": ROW_LIMIT})
            return list(result.keys()), [tuple(row) for row in result]
    except SQLAlchemyError as error:
        message = mask_credentials(str(error), settings)
        logger.warning("Join trees page: query failed: %s", message)
        st.error(f"The query failed: {message}")
        return None
    finally:
        engine.dispose()
