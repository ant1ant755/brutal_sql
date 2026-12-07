"""Errors raised while putting join trees into sentences."""

from brutal_sql.sentences.templates import SentenceTemplateError


class SkeletonSentenceError(SentenceTemplateError):
    """Raised when a join tree cannot be put into a sentence."""


class AttributePhraseError(SentenceTemplateError):
    """Raised when attribute phrases cannot be added to a sentence."""


class AggregationPhraseError(SentenceTemplateError):
    """Raised when an aggregation shape cannot be put into a sentence."""
