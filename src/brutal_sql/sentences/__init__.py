"""Sentences that describe join trees in plain words, for embedding."""

from brutal_sql.sentences.skeleton import (
    SkeletonSentenceError,
    skeleton_sentence,
    tree_sentences,
)
from brutal_sql.sentences.templates import (
    EDGE_TEMPLATES,
    LEFT_BRANCH_TEMPLATE,
    PASSIVE_SEMI_TEMPLATE,
    TABLE_TEMPLATE,
    SentenceTemplateError,
    is_passive_verb,
    phrase_edge,
    phrase_join,
    phrase_left_branch,
    phrase_table,
)

__all__ = [
    "EDGE_TEMPLATES",
    "LEFT_BRANCH_TEMPLATE",
    "PASSIVE_SEMI_TEMPLATE",
    "TABLE_TEMPLATE",
    "SentenceTemplateError",
    "SkeletonSentenceError",
    "is_passive_verb",
    "phrase_edge",
    "phrase_join",
    "phrase_left_branch",
    "phrase_table",
    "skeleton_sentence",
    "tree_sentences",
]
