"""Answer a question on a schema: its best-matching candidates, best first.

answer_question is the first question -> SQL step. answer matches a question
against a PreparedSchema (see prepared_schema), so a page prepares a schema
once and answers many questions; answer_question does both in one call.
The result is an Answer: "answered" when the best score is at least
min_score, "cannot_answer" below it (the schema probably cannot answer the
question). The matches come back either way, to be shown as hints. The best
score of every question is logged, to tune min_score later.

answer_with_operators (which answer_question runs) goes on from retrieval:
the operator pipeline (M5.14) turns the matches into versions, each version
is re-scored against the question and the best one is chosen (M5.15). Its
Answer also holds the chosen version's SQL (values as bound parameters),
its explanation trail and every scored version. With no runnable version
there is nothing to answer with, so the status is cannot_answer.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from brutal_sql.candidates import CandidateError, Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.prepared_schema import (
    DEFAULT_CAPS,
    PreparedSchema,
    prepare_schema,
)
from brutal_sql.runtime import Hint, OperatorError, extract_values, read_hints
from brutal_sql.runtime.answer import (
    AnswerError,
    ChosenVersion,
    ScoredVersion,
    choose_version,
    covers_question,
    score_versions,
)
from brutal_sql.runtime.answer_tables import named_versions
from brutal_sql.runtime.pipeline import expand_candidates
from brutal_sql.runtime.pipeline_model import PipelineLimits
from brutal_sql.runtime.value_model import Value
from brutal_sql.runtime.values import plain_question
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
from brutal_sql.sql import SqlBuildError

logger = logging.getLogger(__name__)

ANSWERED = "answered"
"""Status of an Answer whose matches answer the question."""

CANNOT_ANSWER = "cannot_answer"
"""Status of an Answer whose best score is below min_score: no candidate fits."""
OPERATOR_ERRORS = (
    OperatorError,
    AnswerError,
    EmbeddingError,
    CandidateError,
    SqlBuildError,
)
"""The errors applying the operators may raise, wrapped in ProcessingError."""


@dataclass(frozen=True)
class Answer:
    """The result of a question: its status and its matches, best first.

    After the operators run (answer_with_operators), chosen is the best
    re-scored version (its SQL and trail) and versions every scored
    version, best first; answer alone leaves them empty.
    """

    status: str
    matches: list[Match]
    chosen: ChosenVersion | None = None
    versions: tuple[ScoredVersion, ...] = ()

    @property
    def best_score(self) -> float | None:
        """The score of the first match, or None if there are no matches."""
        return self.matches[0].score if self.matches else None

    @property
    def final_score(self) -> float | None:
        """The re-scored score of the chosen version, or None without one."""
        return self.chosen.score if self.chosen else None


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


def answer_with_operators(
    prepared: PreparedSchema,
    question: str,
    k: int = DEFAULT_TOP_K,
    *,
    min_score: float = DEFAULT_MIN_SCORE,
    limits: PipelineLimits | None = None,
) -> Answer:
    """Answer question: retrieval, then the operator pipeline, then re-scoring.

    The status is answer's (the best match against min_score), and
    CANNOT_ANSWER when no version is runnable or the best version left a
    phrase that asked for an operator unused (covers_hints: every span of
    every hint must be used by one of its steps): its SQL would answer
    another question, so it is never "answered". A CANNOT_ANSWER Answer
    has no chosen version, so no SQL to run; its scored versions are kept
    as hints (ANT-107). limits defaults
    to PipelineLimits(). Raises ProcessingError (with the cause chained) for
    every input answer refuses, a limits that is not PipelineLimits, and a
    question the operators or the encoder cannot handle.
    "under 7" is answered as "less than 7" (values.plain_question); an
    unclear negation ("not much over 7") makes it CANNOT_ANSWER (ANT-123),
    as does a number the chosen version leaves unused (covers_values). A
    version with a [NOT] EXISTS on a table the question does not name is
    never chosen (answer_tables.named_versions).
    """
    _require_limits(limits)
    question, unclear = _plain_question(prepared, question)
    retrieved = answer(prepared, question, k, min_score=min_score)
    hints = read_hints(question)
    try:
        values = extract_values(question, prepared.graph, hints)
        scored = _scored_versions(prepared, question, hints, values, retrieved, limits)
        chosen = choose_version(named_versions(scored, question))
    except OPERATOR_ERRORS as error:
        raise ProcessingError(
            f"cannot apply the operators on schema {prepared.schema!r}: {error}"
        ) from error
    covered = covers_question(chosen, hints, values) and not unclear
    status = retrieved.status if covered else CANNOT_ANSWER
    chosen = chosen if status == ANSWERED else None
    _log_choice(prepared.schema, chosen, len(scored), status)
    return Answer(status, retrieved.matches, chosen, tuple(scored))


def _plain_question(prepared: object, question: object) -> tuple[object, bool]:
    """Return values.plain_question, or input answer refuses as it is."""
    if not isinstance(prepared, PreparedSchema) or not isinstance(question, str):
        return question, False
    return plain_question(question, prepared.graph)


def _scored_versions(
    prepared: PreparedSchema,
    question: str,
    hints: list[Hint],
    values: list[Value],
    retrieved: Answer,
    limits: PipelineLimits | None,
) -> list[ScoredVersion]:
    """Expand the retrieved matches into versions, from the question's hints
    and values; score each against question."""
    versions = expand_candidates(
        question,
        retrieved.matches,
        hints,
        values,
        graph=prepared.graph,
        limits=limits,
    )
    return score_versions(
        question, versions, encoder=prepared.encoder, cache=prepared.cache
    )


def _log_choice(
    schema: str, chosen: ChosenVersion | None, count: int, status: str
) -> None:
    """Log the chosen version's operators and score (no question or value)."""
    if chosen is None:
        logger.info("Schema %r: no version chosen, status %s", schema, status)
        return
    logger.info(
        "Schema %r: chose a version with operators %s from %d, score %.4f",
        schema,
        list(chosen.version.operators),
        count,
        chosen.score,
    )


def _require_limits(limits: object) -> None:
    """Raise ProcessingError unless limits is None or PipelineLimits."""
    if limits is not None and not isinstance(limits, PipelineLimits):
        raise ProcessingError(
            f"limits must be PipelineLimits, got {type(limits).__name__}"
        )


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
    limits: PipelineLimits | None = None,
) -> Answer:
    """Prepare schema (see prepare_schema), then answer question on it with
    the operators (see answer_with_operators).

    question, k, min_score and limits are checked first, before any
    database work. Raises ProcessingError for a bad question, k, min_score
    or limits, and for every error of prepare_schema and
    answer_with_operators.
    """
    try:
        check_question(question, k)
        check_min_score(min_score)
    except EmbeddingError as error:
        raise ProcessingError(f"cannot answer: {error}") from error
    _require_limits(limits)
    prepared = prepare_schema(
        settings,
        schema,
        annotations_file=annotations_file,
        work_folder=work_folder,
        caps=caps,
        encoder=encoder,
        cache=cache,
    )
    return answer_with_operators(
        prepared, question, k, min_score=min_score, limits=limits
    )
