"""Streamlit page "Aggregation shapes" (the code lives in brutal_sql.ui)."""

from brutal_sql.logging_config import configure_logging
from brutal_sql.ui.aggregation_shapes_page import render_aggregation_shapes_page

configure_logging()
render_aggregation_shapes_page()
