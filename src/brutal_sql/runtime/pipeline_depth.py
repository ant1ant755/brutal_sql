"""Per-group operator candidates from below the top-k (ANT-128).

Retrieval scores a candidate by its plain sentence, so the one candidate a
per-group operator can use may rank far below the top-k: for "latest 2
orders per customer" the plain "customer placed orders, on ordered at"
ranks 43rd of 2445, and the pipeline expands only the top 10, so "per
customer" is never used and the question is refused.

deeper_matches finds those candidates. It reads only the hints that name a
group (a "partition": "per customer", "the customer's previous order") and
whose operator is top-N per group, previous row / running total, or the
per-group compare. For each such hint no top-k candidate accepts, it takes
the best-ranked candidates further down the full ranking that the operator
accepts, at most per_operator of them per operator, keeping their own
rank. A deeper candidate must hold exactly one table's rows, each once
(keeps_table_rows: no filter, semi- or anti-join, no LEFT JOIN that adds
rows, no grouping): it was picked for the operator, not for its sentence,
so it may not change the rows the question asks about by itself. The
question's own filters are still applied by the pipeline's WHERE stage.
The result is deterministic (ranking order) and bounded; the extra
matches go through the pipeline's stages like the top-k (expand_candidates
deeper=...), so its version limit still holds.

Other hints never go deeper: an ORDER BY or overall compare hint fits
hundreds of candidates, and a per-group compare with no partition is read
from every WHERE phrase, so going deeper for them would add unrelated
versions to re-scoring.

Known limit: a candidate is checked as it is retrieved, so one the
operator only accepts after a WHERE or AGG fill is not found.
"""

from collections.abc import Sequence

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import Operator, OperatorError
from brutal_sql.runtime.operators.sql_clauses import joined_tables
from brutal_sql.runtime.operators.window_rows import rows_are_table_rows
from brutal_sql.runtime.pipeline_hints import stage_hints
from brutal_sql.runtime.pipeline_steps import pipeline_registry
from brutal_sql.scoring.retrieve import Match

GROUPING_OPERATORS = ("top_n_per_group", "window", "compare_group")
"""The operators whose candidates may come from below the top-k."""
DEFAULT_PER_OPERATOR = 3
"""How many deeper candidates each operator may add."""


def grouping_hints(question: str, hints: Sequence[Hint]) -> dict[str, tuple[Hint, ...]]:
    """Return the hints of each grouping operator that name a partition.

    Hints are routed as the pipeline routes them (stage_hints); an operator
    with no such hint is left out.
    """
    routed = stage_hints(question, hints)
    found = {
        operator: tuple(h for h in routed.get(operator, ()) if _has_partition(h))
        for operator in GROUPING_OPERATORS
    }
    return {operator: kept for operator, kept in found.items() if kept}


def deeper_matches(
    question: str,
    hints: Sequence[Hint],
    top: Sequence[Match],
    ranking: Sequence[Match],
    *,
    graph: Graph,
    per_operator: int = DEFAULT_PER_OPERATOR,
) -> list[Match]:
    """Return the matches of ranking, beyond top, a grouping operator needs.

    For each grouping hint (grouping_hints) that no match of top accepts,
    the first per_operator matches of ranking not in top that keep one
    table's rows (keeps_table_rows) and that the operator accepts with one
    of those hints. Listed once each, in ranking
    order. Raises OperatorError if an argument has the wrong type or
    per_operator is not an int of at least 1.
    """
    _check_input(question, hints, top, ranking, graph, per_operator)
    registry = pipeline_registry(graph)
    top_ids = {match.candidate.candidate_id for match in top}
    below = [
        match
        for match in ranking
        if match.candidate.candidate_id not in top_ids
        and keeps_table_rows(graph, match.candidate)
    ]
    chosen: set[str] = set()
    for name, routed in grouping_hints(question, hints).items():
        operator = registry.get(name)
        if any(_accepts(operator, match, routed, question) for match in top):
            continue
        found = [m for m in below if _accepts(operator, m, routed, question)]
        chosen.update(m.candidate.candidate_id for m in found[:per_operator])
    return [match for match in below if match.candidate.candidate_id in chosen]


def keeps_table_rows(graph: Graph, candidate: Candidate) -> bool:
    """Return True if the candidate's rows are exactly the rows of one of
    its tables, each once (window_rows.rows_are_table_rows)."""
    sql = candidate.sql_template
    return any(
        rows_are_table_rows(graph, sql, table) for table in sorted(joined_tables(sql))
    )


def _accepts(
    operator: Operator, match: Match, hints: Sequence[Hint], question: str
) -> bool:
    """Return True if the operator applies to the match with one of hints."""
    return any(
        operator.applies_to(match.candidate, {"hint": hint, "question": question})
        for hint in hints
    )


def _has_partition(hint: Hint) -> bool:
    """Return True if the hint names a group to partition by."""
    return bool(hint.parameters.get("partition"))


def _check_input(
    question: object,
    hints: object,
    top: object,
    ranking: object,
    graph: object,
    per_operator: object,
) -> None:
    """Raise OperatorError unless every argument has the right type."""
    if not isinstance(question, str):
        raise OperatorError(f"question must be a string, got {type(question).__name__}")
    if not isinstance(graph, Graph):
        raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
    if type(per_operator) is not int or per_operator < 1:
        raise OperatorError("per_operator must be an int of at least 1")
    for name, items, kind in (
        ("hints", hints, Hint),
        ("top", top, Match),
        ("ranking", ranking, Match),
    ):
        if not isinstance(items, Sequence) or not all(
            isinstance(item, kind) for item in items
        ):
            raise OperatorError(f"{name} must be a sequence of {kind.__name__}")
