"""The hook for a question no candidate fits: a Fallback (M5.16).

When answer_with_operators refuses a question (cannot_answer), it hands
the question, the prepared schema and the closest matches (its hints) to a
Fallback, for example a later LLM or a person. A Fallback returns a
FallbackAnswer (SQL with bound parameters, and who gave it) or None. The
default, NoFallback, always returns None, so the answer stays
cannot_answer. No LLM or other dependency is part of this hook.

A FallbackAnswer's SQL is never run here: like every generated SQL it must
go through brutal_sql.flow.run_answer, as the least-privilege reader.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from brutal_sql.errors import ProcessingError
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.runtime.answer_hints import ClosestMatch
from brutal_sql.sql import FilledQuery


@dataclass(frozen=True)
class FallbackAnswer:
    """An answer a Fallback gave: its SQL, who gave it and an optional note.

    query holds SQL with placeholders and the values to bind; run it only
    with run_answer. source names the fallback (e.g. "llm", "person").
    Raises ProcessingError if query is not a FilledQuery or source is not
    non-blank text, or note is not text.
    """

    query: FilledQuery
    source: str
    note: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.query, FilledQuery):
            raise ProcessingError("a FallbackAnswer needs a FilledQuery")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ProcessingError("a FallbackAnswer needs a non-blank source")
        if not isinstance(self.note, str):
            raise ProcessingError("a FallbackAnswer note must be text")


@runtime_checkable
class Fallback(Protocol):
    """Something that may answer a question the operators could not."""

    def handle(
        self,
        question: str,
        schema: PreparedSchema,
        top_matches: tuple[ClosestMatch, ...],
    ) -> FallbackAnswer | None:
        """Return an answer to question on schema, or None to leave it refused.

        top_matches are the closest versions (sentence, score, trail).
        """


class NoFallback:
    """The default Fallback: it never answers, so the question stays refused."""

    def handle(
        self,
        question: str,
        schema: PreparedSchema,
        top_matches: tuple[ClosestMatch, ...],
    ) -> None:
        """Return None: no hand-off is set up."""
        return None


def require_fallback(fallback: object) -> Fallback:
    """Return fallback, or NoFallback() for None.

    Raises ProcessingError if fallback is neither None nor a Fallback (an
    object, not a class, with a handle method).
    """
    if fallback is None:
        return NoFallback()
    if isinstance(fallback, type) or not isinstance(fallback, Fallback):
        raise ProcessingError(
            f"fallback must be a Fallback, got {type(fallback).__name__}"
        )
    return fallback


def ask_fallback(
    fallback: Fallback,
    question: str,
    schema: PreparedSchema,
    top_matches: Sequence[ClosestMatch],
) -> FallbackAnswer | None:
    """Return what fallback (None means NoFallback) answers for question,
    or None.

    Raises ProcessingError (the cause chained) if fallback is not a
    Fallback, top_matches is not a sequence of ClosestMatches, fallback
    raises, or it returns neither None nor a FallbackAnswer. Its error is
    never swallowed: a broken hand-off is an error, not a silent refusal.
    """
    fallback = require_fallback(fallback)
    if not isinstance(top_matches, Sequence) or not all(
        isinstance(match, ClosestMatch) for match in top_matches
    ):
        raise ProcessingError("top_matches must be a sequence of ClosestMatch")
    try:
        result = fallback.handle(question, schema, tuple(top_matches))
    except Exception as error:
        raise ProcessingError(
            f"the fallback {type(fallback).__name__} failed: {type(error).__name__}"
        ) from error
    if result is not None and not isinstance(result, FallbackAnswer):
        raise ProcessingError(
            f"a fallback must return a FallbackAnswer or None, "
            f"got {type(result).__name__}"
        )
    return result
