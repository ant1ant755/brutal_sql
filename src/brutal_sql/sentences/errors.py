"""Errors raised while putting join trees into sentences."""

from brutal_sql.sentences.templates import SentenceTemplateError


class SkeletonSentenceError(SentenceTemplateError):
    """Raised when a join tree cannot be put into a sentence."""
