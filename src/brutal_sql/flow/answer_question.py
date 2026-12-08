"""Answer a question on a schema: its best-matching candidates, best first.

answer_question is the first question -> SQL step. answer matches a question
against a PreparedSchema (see prepared_schema), so a page prepares a schema
once and answers many questions; answer_question does both in one call.
The result is an Answer: "answered" when the best score is at least
min_score, "cannot_answer" below it (the schema probably cannot answer the
question). The matches come back either way, to be shown as hints. The best
score of every question is logged, to tune min_score later.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.prepared_schema import (
    DEFAULT_CAPS,
    PreparedSchema,
    prepare_schema,
)
from brutal_sql.scoring import (
    DEFAULT_MIN_SCORE,
    DEFAULT_TOP_K,
    EmbeddingCache,
    EmbeddingError,
    Match,
    SentenceEncoder,
    check_min_score,
    check_question,
    meets_min_score,
    retrieve,
)

logger = logging.getLogger(__name__)

ANSWERED = "answered"
"""Status of an Answer whose matches answer the question."""

CANNOT_ANSWER = "cannot_answer"
"""Status of an Answer whose best score is below min_score: no candidate fits."""


@dataclass(frozen=True)
class Answer:
    """The result of a question: its status and its matches, best first."""

    status: str
    matches: list[Match]

    @property
    def best_score(self) -> float | None:
        """The score of the first match, or None if there are no matches."""
        return self.matches[0].score if self.matches else None


def answer(
    prepared: PreparedSchema,
    question: str,
    k: int = DEFAULT_TOP_K,
    *,
    min_score: float = DEFAULT_MIN_SCORE,
) -> Answer:
    """Return the min(k, total) candidates of a prepared schema closest to question.

    The status is ANSWERED if the best score is at least min_score (a number
    from 0 to 1), else CANNOT_ANSWER; the matches are returned either way.
    Raises ProcessingError (with the cause chained) if prepared is not a
    PreparedSchema, question is not a non-blank string, k is not an integer
    of at least 1, min_score is not a number from 0 to 1, or the question
    cannot be embedded or matched.
    """
    if not isinstance(prepared, PreparedSchema):
        raise ProcessingError(f"not a PreparedSchema: {type(prepared).__name__}")
    try:
        check_min_score(min_score)
        matches = retrieve(
            question,
            prepared.index,
            prepared.candidates,
            k,
            encoder=prepared.encoder,
            cache=prepared.cache,
        )
    except EmbeddingError as error:
        raise ProcessingError(
            f"cannot answer on schema {prepared.schema!r}: {error}"
        ) from error
    return _judge(prepared.schema, question, matches, min_score)


def _judge(
    schema: str, question: str, matches: list[Match], min_score: float
) -> Answer:
    """Return the Answer of matches against min_score, logging the best score."""
    result = Answer(
        ANSWERED if meets_min_score(matches, min_score) else CANNOT_ANSWER, matches
    )
    logger.info(
        "Question %r on schema %r: best score %s, min_score %s, status %s",
        question,
        schema,
        "none" if result.best_score is None else f"{result.best_score:.4f}",
        min_score,
        result.status,
    )
    return result


def answer_question(
    settings: ConnectionSettings,
    schema: str,
    question: str,
    k: int = DEFAULT_TOP_K,
    *,
    annotations_file: Path,
    work_folder: Path,
    caps: Caps = DEFAULT_CAPS,
    encoder: SentenceEncoder | None = None,
    cache: EmbeddingCache | None = None,
    min_score: float = DEFAULT_MIN_SCORE,
) -> Answer:
    """Prepare schema (see prepare_schema), then answer question on it.

    question, k and min_score are checked first, before any database work.
    Raises ProcessingError for a bad question, k or min_score, and for every
    error of prepare_schema and answer.
    """
    try:
        check_question(question, k)
        check_min_score(min_score)
    except EmbeddingError as error:
        raise ProcessingError(f"cannot answer: {error}") from error
    prepared = prepare_schema(
        settings,
        schema,
        annotations_file=annotations_file,
        work_folder=work_folder,
        caps=caps,
        encoder=encoder,
        cache=cache,
    )
    return answer(prepared, question, k, min_score=min_score)
