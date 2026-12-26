"""Helpers of answer_with_operators (answer_question.py), kept apart so that
module stays short.

choose_fitting puts every scored version whose [NOT] EXISTS contradicts the
question's negation last (answer_exists, ANT-127), chooses the first one
and says how its EXISTS fits the question. log_choice logs the choice (no
question or value) and require_limits checks the pipeline limits.
"""

import logging

from brutal_sql.errors import ProcessingError
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.runtime.answer import ChosenVersion, ScoredVersion, choose_version
from brutal_sql.runtime.answer_exists import FITS, exists_fit, order_by_exists
from brutal_sql.runtime.pipeline_model import PipelineLimits

logger = logging.getLogger("brutal_sql.flow.answer_question")


def choose_fitting(
    prepared: PreparedSchema, question: str, scored: list[ScoredVersion]
) -> tuple[list[ScoredVersion], ChosenVersion | None, str]:
    """Return scored with contradicting versions last (order_by_exists),
    the chosen (first) version, and its answer_exists.exists_fit (FITS when
    there is none). Raises AnswerError as those do."""
    ordered = order_by_exists(scored, question, prepared.graph)
    chosen = choose_version(ordered)
    if chosen is None:
        return ordered, None, FITS
    return ordered, chosen, exists_fit(chosen.version, question, prepared.graph)


def log_choice(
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


def require_limits(limits: object) -> None:
    """Raise ProcessingError unless limits is None or PipelineLimits."""
    if limits is not None and not isinstance(limits, PipelineLimits):
        raise ProcessingError(
            f"limits must be PipelineLimits, got {type(limits).__name__}"
        )
