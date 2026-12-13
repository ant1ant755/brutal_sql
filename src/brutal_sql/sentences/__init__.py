"""Sentences that describe join trees in plain words, for embedding."""

from brutal_sql.sentences.aggregation import AGGREGATE_WORD, aggregation_sentence
from brutal_sql.sentences.attributes import (
    AttributeVariant,
    attribute_variants,
    key_columns,
    phrasable_columns,
    summary_columns,
)
from brutal_sql.sentences.derived import (
    BLANK,
    INCLUDING_NONE,
    OPERATOR_WORDS,
    SlotPhrase,
    derived_column_phrase,
    derived_edge_phrase,
    derived_items_phrase,
    value_slot_phrase,
)
from brutal_sql.sentences.errors import AggregationPhraseError, AttributePhraseError
from brutal_sql.sentences.recursive import AT_ANY_LEVEL, recursive_sentence
from brutal_sql.sentences.skeleton import (
    SkeletonSentenceError,
    sentence_subjects,
    skeleton_sentence,
    slotted_sentence,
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
from brutal_sql.sentences.value_slots import ValueSlotSentence, value_slot_sentences

__all__ = [
    "AGGREGATE_WORD",
    "AggregationPhraseError",
    "aggregation_sentence",
    "AttributePhraseError",
    "AttributeVariant",
    "attribute_variants",
    "key_columns",
    "phrasable_columns",
    "summary_columns",
    "BLANK",
    "INCLUDING_NONE",
    "OPERATOR_WORDS",
    "SlotPhrase",
    "derived_column_phrase",
    "derived_edge_phrase",
    "derived_items_phrase",
    "value_slot_phrase",
    "ValueSlotSentence",
    "value_slot_sentences",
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
    "sentence_subjects",
    "skeleton_sentence",
    "slotted_sentence",
    "tree_sentences",
    "AT_ANY_LEVEL",
    "recursive_sentence",
]
