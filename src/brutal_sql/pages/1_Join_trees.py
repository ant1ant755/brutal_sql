"""Streamlit page "Join trees" (the code lives in brutal_sql.ui)."""

from brutal_sql.logging_config import configure_logging
from brutal_sql.ui.join_trees_page import render_join_trees_page

configure_logging()
render_join_trees_page()
