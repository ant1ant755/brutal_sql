"""The deeper per-group matches of a question on a prepared schema (ANT-128).

deeper_matches_of ranks every candidate of the prepared schema against the
question, and lets pipeline_depth.deeper_matches pick the few a per-group
operator needs from below the retrieved top-k. answer_with_operators hands
them to expand_candidates (deeper=...), which expands them after the
top-k, within the same version limit. The full ranking is only built when
the question has a per-group hint, so other questions cost nothing more.
"""

from collections.abc import Sequence

from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.pipeline_depth import deeper_matches, grouping_hints
from brutal_sql.runtime.value_model import Value
from brutal_sql.scoring.retrieve import Match, retrieve


def deeper_matches_of(
    prepared: PreparedSchema,
    question: str,
    matches: Sequence[Match],
    hints: Sequence[Hint],
    values: Sequence[Value],
) -> list[Match]:
    """Return the matches below matches (the retrieved top-k) that a
    per-group hint of the question needs (pipeline_depth.deeper_matches,
    which reads values); [] when the question has no per-group hint.

    Raises OperatorError if prepared is not a PreparedSchema, question is
    not a string or hints is not a sequence of Hint, and every error of
    retrieve and deeper_matches.
    """
    if not isinstance(prepared, PreparedSchema):
        raise OperatorError(f"not a PreparedSchema: {type(prepared).__name__}")
    if not isinstance(question, str) or not _all_hints(hints):
        raise OperatorError("needs the question and a sequence of its Hints")
    if not grouping_hints(question, hints):
        return []
    ranking = retrieve(
        question,
        prepared.index,
        prepared.candidates,
        len(prepared.candidates),
        encoder=prepared.encoder,
        cache=prepared.cache,
    )
    return deeper_matches(
        question, hints, matches, ranking, graph=prepared.graph, values=values
    )


def _all_hints(hints: object) -> bool:
    """Return True if hints is a sequence of Hint."""
    return isinstance(hints, Sequence) and all(isinstance(hint, Hint) for hint in hints)
