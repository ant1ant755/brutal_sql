"""Judge and refuse an answered question (M5.16), for answer_with_operators.

fits_question decides whether the chosen version answers the question:
retrieval and re-scoring both meet min_score and the version covers the
question (covers_question). Otherwise refuse_question builds the
cannot_answer Answer, with no SQL, its 3 closest versions as hints and a
reason naming the real cause, then hands it to the Fallback. Every
fallback is logged (question, best retrieval and re-scored scores and
reason), to tune min_score; no credential is ever known here.
"""

import logging
from dataclasses import replace

from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_model import (
    ANSWERED,
    ANSWERED_BY_FALLBACK,
    CANNOT_ANSWER,
    Answer,
)
from brutal_sql.flow.fallback import Fallback, ask_fallback
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.runtime.answer import AnswerError, ChosenVersion, covers_question
from brutal_sql.runtime.answer_exists import CONTRADICTS, NAMED
from brutal_sql.runtime.answer_groups import drops_grouping
from brutal_sql.runtime.answer_hints import (
    RefusalFacts,
    closest_matches,
    refusal_reason,
)
from brutal_sql.runtime.answer_totals import drops_total

logger = logging.getLogger(__name__)


def fits_question(
    retrieved: Answer, chosen: ChosenVersion | None, facts: RefusalFacts
) -> bool:
    """True when chosen answers the question of facts: retrieved is
    ANSWERED, chosen exists and its re-scored score meets min_score, the
    question has no unclear negation, chosen's [NOT] EXISTS does not
    contradict its negation (answer_exists, ANT-127), chosen covers it
    (covers_question; an EXISTS the question names may meet a negated
    comparison) and a "per <group>" question is not answered by one
    ungrouped number (answer_groups.drops_grouping, ANT-130), and a
    "total <column>" question is answered with a SUM of that column
    (answer_totals.drops_total, ANT-134), and a counted question is
    answered by groups that are its subject's rows (facts.other_groups,
    answer_counted, ANT-134).

    Raises ProcessingError if retrieved is not an Answer or facts is not
    RefusalFacts; AnswerError as covers_question does.
    """
    _require_inputs(retrieved, facts)
    return (
        retrieved.status == ANSWERED
        and chosen is not None
        and chosen.score >= facts.min_score
        and not facts.unclear
        and facts.exists != CONTRADICTS
        and covers_question(
            chosen, facts.hints, facts.values, exists_named=facts.exists == NAMED
        )
        and not drops_grouping(chosen.version, facts.groups)
        and not drops_total(chosen.version, facts.totals)
        and facts.other_groups is None
    )


def refuse_question(
    prepared: PreparedSchema,
    question: str,
    retrieved: Answer,
    facts: RefusalFacts,
    fallback: Fallback | None,
) -> Answer:
    """Return the CANNOT_ANSWER Answer of question on prepared: no SQL,
    retrieved's matches, the scored versions of facts, the 3 closest as
    hints and the refusal reason. It is handed to fallback (None means
    NoFallback): a FallbackAnswer gives the same Answer with status
    ANSWERED_BY_FALLBACK and the answer in its fallback field. Every
    fallback is logged with the question, scores, reason and outcome, a
    failing one too (then its error is raised again).

    Raises ProcessingError (cause chained) if retrieved is not an Answer,
    facts is not RefusalFacts or holds no refusal cause, and for every
    error of ask_fallback.
    """
    _require_inputs(retrieved, facts)
    try:
        reason = refusal_reason(facts)
        hints = closest_matches(facts.scored)
    except AnswerError as error:
        raise ProcessingError(f"cannot explain the refusal: {error}") from error
    refused = Answer(
        CANNOT_ANSWER, retrieved.matches, None, tuple(facts.scored), hints, reason
    )
    try:
        given = ask_fallback(fallback, question, prepared, hints)
    except ProcessingError:
        _log_fallback(prepared.schema, question, refused, "failed")
        raise
    outcome = "gave no answer" if given is None else "answered"
    _log_fallback(prepared.schema, question, refused, outcome)
    if given is None:
        return refused
    return replace(refused, status=ANSWERED_BY_FALLBACK, fallback=given)


def _log_fallback(schema: str, question: str, refused: Answer, outcome: str) -> None:
    """Log a refused question for threshold tuning (no credential is known
    here): its question, best retrieval and re-scored scores, reason and
    outcome ("answered", "gave no answer" or "failed"; a failure's own
    message is never logged, it may hold anything)."""
    top = refused.versions[0].score if refused.versions else None
    logger.info(
        "Fallback for question %r on schema %r: best score %s, re-scored %s, "
        "reason %r, fallback %s",
        question,
        schema,
        _score_text(refused.best_score),
        _score_text(top),
        refused.reason,
        outcome,
    )


def _score_text(score: float | None) -> str:
    """Return score with 4 decimals, or "none"."""
    return "none" if score is None else f"{score:.4f}"


def _require_inputs(retrieved: object, facts: object) -> None:
    """Raise ProcessingError unless retrieved is an Answer and facts
    RefusalFacts."""
    if not isinstance(retrieved, Answer) or not isinstance(facts, RefusalFacts):
        raise ProcessingError("needs the retrieved Answer and its RefusalFacts")
