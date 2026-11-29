"""The "Aggregation shapes" page: the aggregation layer of one schema.

Pick a schema, max_tables, max_groupby and max_aggs (plus the optional
annotations file and tables to leave out, as on the "Join trees" page). The
page checks the M2.09 size estimate first and shows its error when the run
is too big. Otherwise it shows the M2.10 count report with the estimate,
then the shapes of a chosen join tree, grouped by number of group columns,
each with its SQL template. A shape can be run with one function in every
slot, showing its first 20 rows. Errors name a database only by host, port
and name; driver text is masked.
"""

import logging
from typing import Any

import streamlit as st
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from brutal_sql.db.credential_masking import mask_credentials
from brutal_sql.db.environment import connection_settings_from_environment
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
from brutal_sql.ui.join_trees_page import MAX_TABLES, MIN_TABLES, load_graph

logger = logging.getLogger(__name__)

PAGE_TITLE = "Aggregation shapes"
MAX_CAP, DEFAULT_CAP, DEFAULT_TABLES, ROW_LIMIT = 3, 1, 2, 20
CANDIDATE_LIMIT = MAX_CANDIDATES
Inputs = tuple[str, int, int, int, str, str]


def read_inputs() -> Inputs | None:
    """Draw the inputs; return them once "Show" has been pressed, else None."""
    schema = st.text_input("Schema name", value="", key="agg_schema")
    tables = st.number_input(
        "max_tables", MIN_TABLES, MAX_TABLES, DEFAULT_TABLES, key="agg_max_tables"
    )
    groupby = st.number_input("max_groupby", 0, MAX_CAP, DEFAULT_CAP, key="max_groupby")
    aggs = st.number_input("max_aggs", 0, MAX_CAP, DEFAULT_CAP, key="max_aggs")
    annotations, left_out = read_filters()
    if st.button("Show aggregation shapes", key="agg_show"):
        caps = (int(tables), int(groupby), int(aggs))
        st.session_state["agg_inputs"] = (schema.strip(), *caps, annotations, left_out)
    return st.session_state.get("agg_inputs")


def read_filters() -> tuple[str, str]:
    """Draw the annotations file and left-out tables inputs."""
    annotations = st.text_input(
        "Annotations file (JSON path, optional)", value="", key="agg_annotations"
    )
    left_out = st.text_input(
        "Leave out tables (comma separated, optional)", value="", key="agg_left_out"
    )
    return annotations.strip(), left_out


def checked_trees(graph: Graph, inputs: Inputs) -> list[JoinTree] | None:
    """Return the run's trees, or show the M2.09 error and return None."""
    _, tables, groupby, aggs, _, _ = inputs
    try:
        return check_candidate_limit(graph, tables, groupby, aggs, CANDIDATE_LIMIT)
    except CandidateLimitError as error:
        logger.warning("Aggregation shapes page: run too big: %s", error)
        st.error(str(error))
        return None


def show_report(graph: Graph, inputs: Inputs) -> None:
    """Show the M2.10 count report with the M2.09 estimate."""
    _, tables, groupby, aggs, _, _ = inputs
    rows = count_aggregation_shapes(graph, tables, groupby, aggs)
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


def choose_tree(trees: list[JoinTree]) -> JoinTree:
    """Draw the tree selector and return the chosen tree."""
    labels = [f"{tree_key_text(tree)} (root {tree.root})" for tree in trees]
    chosen = st.selectbox(
        "Join tree", range(len(trees)), format_func=labels.__getitem__, key="agg_tree"
    )
    return trees[chosen]


def show_shapes(graph: Graph, shapes: list[NamedShape]) -> None:
    """Show the shapes grouped by number of group columns, with SQL templates."""
    st.metric("Shapes of this tree", len(shapes))
    by_groups: dict[int, list[NamedShape]] = {}
    for named in shapes:
        by_groups.setdefault(len(named.shape.group_columns), []).append(named)
    for size, group in sorted(by_groups.items()):
        with st.expander(f"{size} group columns: {len(group)} shapes"):
            for named in group:
                st.caption(named.shape_id)
                st.code(build_aggregation_sql(graph, named.shape), language="sql")


def run_shape(graph: Graph, inputs: Inputs, shapes: list[NamedShape]) -> None:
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
    named = shapes[chosen]
    template = build_aggregation_sql(graph, named.shape)
    sql = fill_agg_slots(template, {s.slot_id: function for s in named.shape.agg_slots})
    st.dataframe(query_rows(inputs[0], f"SELECT * FROM ({sql}) AS q LIMIT {ROW_LIMIT}"))


def query_rows(schema: str, sql: str) -> list[dict[str, Any]]:
    """Run sql on the schema's database; show a masked error and return []."""
    settings = connection_settings_from_environment(schema)
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            return [dict(row._mapping) for row in connection.execute(text(sql))]
    except SQLAlchemyError as error:
        message = mask_credentials(str(error), settings)
        logger.warning("Aggregation shapes page: query failed: %s", message)
        st.error(f"The query failed: {message}")
        return []
    finally:
        engine.dispose()


def render_aggregation_shapes_page() -> None:
    """Render the page."""
    st.title(PAGE_TITLE)
    inputs = read_inputs()
    if inputs is None:
        return
    if not inputs[0]:
        st.info("Enter a schema name.")
        return
    graph = load_graph(inputs[0], inputs[4], inputs[5])
    trees = None if graph is None else checked_trees(graph, inputs)
    if graph is None or not trees:
        return
    show_report(graph, inputs)
    tree = choose_tree(trees)
    shapes = generate_aggregation_shapes(graph, tree, inputs[2], inputs[3])
    show_shapes(graph, shapes)
    if shapes:
        run_shape(graph, inputs, shapes)
