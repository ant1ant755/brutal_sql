"""Sentences that describe join trees in plain words, for embedding."""

from brutal_sql.sentences.templates import (
    EDGE_TEMPLATES,
    TABLE_TEMPLATE,
    SentenceTemplateError,
    phrase_edge,
    phrase_table,
)

__all__ = [
    "EDGE_TEMPLATES",
    "TABLE_TEMPLATE",
    "SentenceTemplateError",
    "phrase_edge",
    "phrase_table",
]
