"""Streamlit page "Ask" (the code lives in brutal_sql.ui)."""

from brutal_sql.logging_config import configure_logging
from brutal_sql.ui.ask_page import render_ask_page

configure_logging()
render_ask_page()
