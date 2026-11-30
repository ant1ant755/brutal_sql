"""Sentences that describe join trees in plain words, for embedding."""

from brutal_sql.sentences.skeleton import SkeletonSentenceError, skeleton_sentence
from brutal_sql.sentences.templates import (
    EDGE_TEMPLATES,
    PASSIVE_SEMI_TEMPLATE,
    TABLE_TEMPLATE,
    SentenceTemplateError,
    is_passive_verb,
    phrase_edge,
    phrase_join,
    phrase_table,
)

__all__ = [
    "EDGE_TEMPLATES",
    "PASSIVE_SEMI_TEMPLATE",
    "TABLE_TEMPLATE",
    "SentenceTemplateError",
    "SkeletonSentenceError",
    "is_passive_verb",
    "phrase_edge",
    "phrase_join",
    "phrase_table",
    "skeleton_sentence",
]
