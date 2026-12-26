"""Per-group operator candidates from below the top-k (ANT-128).

Retrieval scores a candidate by its plain sentence, so the one candidate a
per-group operator can use may rank far below the top-k: for "latest 2
orders per customer" the plain "customer placed orders, on ordered at"
ranks 43rd of 2445, and the pipeline expands only the top 10, so "per
customer" is never used and the question is refused.

deeper_matches finds those candidates. It reads only the hints that name a
group (a "partition": "per customer", "the customer's previous order") and
whose operator is top-N per group, previous row / running total, or the
per-group compare, and only for a plain question (depth_guards: no value,
no word the pipeline cannot read, such as a name or a place, and no word
of a hint other than the grouping hints, such as "spent": ANT-130). For each
such hint no top-k candidate accepts, it takes the best-ranked candidates
further down the full ranking that read one table only (no JOIN, no
WHERE / EXISTS, no grouping), the table the question ranks, whose window
reads only that table and partitions by a NOT NULL foreign key to the
partition's table (depth_guards): at most per_operator of them per
operator, keeping their own rank. The result is deterministic (ranking order) and
bounded; the extra matches go through the pipeline's stages like the
top-k (expand_candidates deeper=...), so its version limit still holds.

Other hints never go deeper: an ORDER BY or overall compare hint fits
hundreds of candidates, and a per-group compare with no partition is read
from every WHERE phrase, so going deeper for them would add unrelated
versions to re-scoring.

Known limit: a candidate is checked as it is retrieved, so one the
operator only accepts after a WHERE or AGG fill is not found.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import islice

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.depth_guards import (
    asks_only_window_columns,
    fits_single_table,
    is_plain_question,
    single_table,
    window_fits,
)
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import Operator, OperatorError
from brutal_sql.runtime.pipeline_hints import stage_hints
from brutal_sql.runtime.pipeline_steps import pipeline_registry
from brutal_sql.runtime.value_model import Value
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
        operator: tuple(
            hint for hint in routed.get(operator, ()) if _has_partition(hint)
        )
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
    values: Sequence[Value],
    per_operator: int = DEFAULT_PER_OPERATOR,
) -> list[Match]:
    """Return the matches of ranking, beyond top, a grouping operator needs.

    Nothing unless the question is plain (depth_guards.is_plain_question:
    no value, only known words). Only the words of the grouping hints are
    known: a deeper version applies no other hint, so the word of one
    ("spent" of an agg_fill SUM) means nothing deeper (ANT-130). Then, for
    each grouping hint (grouping_hints) that no match of top accepts: the
    first per_operator matches of ranking not in top that read one table
    only, the table the
    question ranks (fits_single_table), that the operator accepts with one
    of those hints, and whose window reads only that table, partitions by
    a NOT NULL foreign key (window_fits) and reads every column the
    question names (asks_only_window_columns). Each is listed once, in
    ranking order. Raises OperatorError if an
    argument has the wrong type or per_operator is not an int of at least 1.
    """
    _check_input(question, hints, (top, ranking), (graph, values), per_operator)
    routed = grouping_hints(question, hints)
    group_hints = tuple(hint for found in routed.values() for hint in found)
    if not routed or not is_plain_question(question, group_hints, tuple(values), graph):
        return []
    top_ids = {match.candidate.candidate_id for match in top}
    below = [
        match
        for match in ranking
        if match.candidate.candidate_id not in top_ids
        and single_table(match.candidate.sql_template) is not None
    ]
    chosen = _chosen_ids(_Search(question, graph, top, below, per_operator), routed)
    return [match for match in below if match.candidate.candidate_id in chosen]


@dataclass(frozen=True)
class _Search:
    """What the search for deeper matches reads."""

    question: str
    graph: Graph
    top: Sequence[Match]
    below: Sequence[Match]
    per_operator: int


def _chosen_ids(search: _Search, routed: dict[str, tuple[Hint, ...]]) -> set[str]:
    """Return the ids of the deeper matches each grouping operator takes."""
    registry = pipeline_registry(search.graph)
    chosen: set[str] = set()
    for name, group_hints in routed.items():
        operator = registry.get(name)
        if any(
            _accepts(operator, match, group_hints, search.question)
            for match in search.top
        ):
            continue
        fitting = (
            match
            for match in search.below
            if _fits(search, operator, match.candidate, group_hints)
        )
        chosen.update(
            match.candidate.candidate_id
            for match in islice(fitting, search.per_operator)
        )
    return chosen


def _fits(
    search: _Search, operator: Operator, candidate: Candidate, hints: Sequence[Hint]
) -> bool:
    """Return True if, for one of hints, the candidate is the one table the
    question ranks (fits_single_table), the operator applies to it, and its
    window stays in that table and reads every column the question names
    (window_fits, asks_only_window_columns)."""
    table = single_table(candidate.sql_template)
    for hint in hints:
        parameters = {"hint": hint, "question": search.question}
        if (
            table is not None
            and fits_single_table(search.question, hint, candidate, search.graph)
            and operator.applies_to(candidate, parameters)
            and _window_reads_the_question(search, operator, candidate, hint, table)
        ):
            return True
    return False


def _window_reads_the_question(
    search: _Search, operator: Operator, candidate: Candidate, hint: Hint, table: str
) -> bool:
    """Return True if the operator's window on candidate stays in table and
    reads every column the question names."""
    parameters = {"hint": hint, "question": search.question}
    sql = operator.apply(candidate, parameters).sql_template
    partition = str(hint.parameters["partition"])
    return window_fits(sql, table, partition, search.graph) and (
        asks_only_window_columns(search.question, sql, table, search.graph)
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
    match_lists: tuple[object, object],
    graph_and_values: tuple[object, object],
    per_operator: object,
) -> None:
    """Raise OperatorError unless every argument has the right type;
    match_lists is (top, ranking), graph_and_values (graph, values)."""
    graph, values = graph_and_values
    if not isinstance(question, str):
        raise OperatorError(f"question must be a string, got {type(question).__name__}")
    if not isinstance(graph, Graph):
        raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
    if type(per_operator) is not int or per_operator < 1:
        raise OperatorError("per_operator must be an int of at least 1")
    for name, items, kind in (
        ("hints", hints, Hint),
        ("top", match_lists[0], Match),
        ("ranking", match_lists[1], Match),
        ("values", values, Value),
    ):
        if not isinstance(items, Sequence) or not all(
            isinstance(item, kind) for item in items
        ):
            raise OperatorError(f"{name} must be a sequence of {kind.__name__}")
