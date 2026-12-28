"""Helpers of answer_with_operators (answer_question.py), kept apart so that
module stays short.

choose_fitting puts every scored version whose [NOT] EXISTS contradicts the
question's negation last (answer_exists, ANT-127), chooses the first one
and says how its EXISTS fits the question. embedded_text is the text
retrieval embeds and asked_parts what the question asks besides its
hints (count_wording, answer_totals, answer_counted: ANT-134). log_choice
logs the choice (no question or value) and require_limits checks the
pipeline limits.
"""

import logging

from brutal_sql.errors import ProcessingError
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.runtime import Hint, read_hints
from brutal_sql.runtime.answer import ChosenVersion, ScoredVersion, choose_version
from brutal_sql.runtime.answer_counted import groups_other_rows
from brutal_sql.runtime.answer_exists import (
    CONTRADICTS,
    FITS,
    NAMED,
    exists_fit,
    negated_tables,
    order_by_exists,
)
from brutal_sql.runtime.answer_totals import asked_totals
from brutal_sql.runtime.count_wording import count_wording, counted_subject
from brutal_sql.runtime.operators.sql_clauses import has_group_by
from brutal_sql.runtime.pipeline_model import PipelineLimits

# Logged as answer_question: these helpers log its choices, and the existing
# log tests listen on that logger's name.
logger = logging.getLogger("brutal_sql.flow.answer_question")


def choose_fitting(
    prepared: PreparedSchema, question: str, scored: list[ScoredVersion]
) -> tuple[list[ScoredVersion], ChosenVersion | None, str]:
    """Return scored with contradicting versions last (order_by_exists),
    the chosen (first) version, and its answer_exists.exists_fit (FITS when
    there is none). When the question negates a table, a version chosen
    over a better-scored one must be a safe promotion (is_safe_promotion),
    else CONTRADICTS is returned, so the question is refused. Raises
    AnswerError as those do."""
    ordered = order_by_exists(scored, question, prepared.graph)
    chosen = choose_version(ordered)
    if chosen is None:
        return ordered, None, FITS
    exists = exists_fit(chosen.version, question, prepared.graph)
    promoted = ordered[0] is not scored[0]
    negates = bool(negated_tables(question, prepared.graph))
    if promoted and negates and not is_safe_promotion(chosen, exists):
        exists = CONTRADICTS
    return ordered, chosen, exists


def is_safe_promotion(chosen: ChosenVersion, exists: str) -> bool:
    """Return True if a version chosen over a better-scored contradicting
    one may answer: its [NOT] EXISTS is NAMED by the question and it is no
    aggregate over the whole table ("products with no orders" is never a
    count of such products)."""
    candidate = chosen.version.candidate
    ungrouped = candidate.is_aggregation and not has_group_by(candidate.sql_template)
    return exists == NAMED and not ungrouped


def embedded_text(prepared: object, question: object) -> object:
    """Return the text retrieval embeds: count_wording of the question
    ("the most orders" as "the highest number of orders", ANT-134), or
    input answer_with_operators refuses, as it is.

    The parameters are object, as answer_question._plain_question's are,
    so that bad input reaches answer's own ProcessingError rather than a
    TypeError raised here.
    """
    if not isinstance(prepared, PreparedSchema) or not isinstance(question, str):
        return question
    return count_wording(question, read_hints(question), prepared.graph)


def asked_parts(
    prepared: PreparedSchema,
    question: str,
    hints: list[Hint],
    chosen: ChosenVersion | None,
) -> dict[str, object]:
    """Return the RefusalFacts fields of ANT-134: the question's "total
    <column>" phrases (answer_totals.asked_totals), and the subject of a
    counted question when the chosen version groups by other rows
    (answer_counted.groups_other_rows), else None."""
    graph = prepared.graph
    subject = counted_subject(question, hints, graph)
    other = chosen is not None and groups_other_rows(chosen.version, subject, graph)
    return {
        "totals": asked_totals(question, graph),
        "other_groups": subject if other else None,
    }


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
