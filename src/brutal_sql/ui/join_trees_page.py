"""The "Join trees" page: the join layer of one schema, its counts and SQL.

Pick a schema, max_tables and (optionally) an annotations file, then show the
M1.26 count table and every distinct join tree, grouped by size and type,
each with its SQL. Below them, the aggregation section (max_groupby and
max_aggs) shows the M2.10 report and, for a chosen tree, its aggregation
shapes, which can be run. The inputs are kept after "Show join trees", so
choosing a tree or running a shape keeps the page. An incomplete ontology
shows the validator's error and no trees. Errors name a database only by
host, port and name.
"""

import logging
from pathlib import Path

import streamlit as st

from brutal_sql.db.environment import connection_settings_from_environment
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.join_report import count_join_trees
from brutal_sql.flow.join_tree_view import group_trees, load_join_graph
from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.graph import Graph, canonical_key
from brutal_sql.sql import build_join_sql
from brutal_sql.ui.aggregation_section import read_caps, show_aggregation

logger = logging.getLogger(__name__)

PAGE_TITLE = "Join trees"
MIN_TABLES, MAX_TABLES, DEFAULT_TABLES = 1, 6, 3


def read_inputs() -> tuple[str, int, str, str, bool]:
    """Draw the inputs; return schema, max_tables, annotations path, left out, go."""
    schema = st.text_input("Schema name", value="", key="schema")
    max_tables = st.number_input(
        "max_tables",
        min_value=MIN_TABLES,
        max_value=MAX_TABLES,
        value=DEFAULT_TABLES,
        key="max_tables",
    )
    annotations = st.text_input(
        "Annotations file (JSON path, optional)", value="", key="annotations"
    )
    left_out = st.text_input(
        "Leave out tables (comma separated, optional)", value="", key="left_out"
    )
    go = st.button("Show join trees", key="show")
    return schema.strip(), int(max_tables), annotations.strip(), left_out, go


def load_graph(schema: str, annotations: str, left_out: str) -> Graph | None:
    """Return the validated graph, or show the error and return None."""
    try:
        settings = connection_settings_from_environment(schema)
        path = Path(annotations) if annotations else None
        return load_join_graph(settings, path, left_out.split(","))
    except ProcessingError as error:
        logger.warning("Join trees page could not load schema %r: %s", schema, error)
        st.error(str(error))
        return None


def show_counts(graph: Graph, max_tables: int) -> None:
    """Show the total and the count table by size and join type."""
    rows = count_join_trees(graph, max_tables)
    st.metric("Total join trees", sum(row.total for row in rows))
    st.table(
        [
            {
                "n": row.tables,
                "Total": row.total,
                "Inner only": row.inner_only,
                "With LEFT": row.with_left,
                "With ANTI": row.with_anti,
                "With SEMI": row.with_semi,
            }
            for row in rows
        ]
    )


def show_trees(graph: Graph, max_tables: int) -> None:
    """Show every distinct tree, grouped by size and type, with its SQL."""
    groups = group_trees(find_all_join_variants(graph, max_tables))
    for (size, label), trees in groups.items():
        with st.expander(f"{size} tables, {label}: {len(trees)} trees"):
            for tree in trees:
                st.caption(f"root {tree.root}: {canonical_key(tree).edges}")
                st.code(build_join_sql(graph, tree), language="sql")


def render_join_trees_page() -> None:
    """Render the page."""
    st.title(PAGE_TITLE)
    *inputs, go = read_inputs()
    caps = read_caps()
    if go:
        st.session_state["join_inputs"] = tuple(inputs)
    if "join_inputs" not in st.session_state:
        return
    schema, max_tables, annotations, left_out = st.session_state["join_inputs"]
    if not schema:
        st.info("Enter a schema name.")
        return
    graph = load_graph(schema, annotations, left_out)
    if graph is None:
        return
    show_counts(graph, max_tables)
    show_trees(graph, max_tables)
    show_aggregation(graph, schema, max_tables, caps)
