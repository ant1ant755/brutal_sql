"""The operator pipeline: apply the operators to the top-k candidates (M5.14).

expand_candidates turns the retrieved matches of a question into versions,
each a runnable candidate with the operators applied to it, in this fixed
order (rule 1):

    WHERE (and HAVING) -> AGG fill -> top-N per group -> previous row /
    running total -> per-group compare -> ORDER BY + LIMIT -> overall
    compare -> ratio -> UNION

HAVING has no stage of its own: the WHERE operator writes HAVING for a
filter on an aggregate. At each stage a version is kept and branched once
for each reading that applies (pipeline_steps.py), so every operator gives
one version with it and one without, and an ambiguous hint ("the most":
MAX, or ORDER BY + LIMIT 1) gives one version per meaning. Re-scoring
(M5.15) picks the answer. A version has at most max_operators operators
(AGG fill not counted); a question gets at most max_runtime_versions
versions: beyond that the least applied are cut, with a logged warning.

Only runnable versions are returned: every {aggN} filled, every value slot
bound, and any ordering AGG fill passed on applied. Equal versions (same
SQL and bound values) are listed once. Versions come in a fixed order: by
match rank, then stage, then where the hint is in the question; UNION
versions, built from pairs of matches, come last.

Known limits:
* Steps are listed in stage order, but compare_overall's condition goes
  before an ORDER BY already there: the SQL compares, then limits.
* compare_overall's AVG is over the whole table, not the rows a WHERE kept.
* UNION pairs untouched matches only: "ordered or complained in 2026" is
  not answered.
* compare_group form 2 never combines with a WHERE value (ANT-101).
* compare_overall's "= MAX" / "= MIN" over a grouped COUNT or AGG is not
  built on a filtered version (one with a value slot): ORDER BY + LIMIT
  answers "from UK with the most orders" (ANT-124).
* ORDER BY + LIMIT after a window (ANT-121). A day gap is filtered only in
  window_day_gap.py's one form ("more than 30 days after the previous
  order", ANT-122).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.union import UnionOperator, union_pairs
from brutal_sql.runtime.pipeline_hints import stage_hints, where_steps, window_values
from brutal_sql.runtime.pipeline_model import (
    PipelineLimits,
    Step,
    Version,
    strongest_distinct,
)
from brutal_sql.runtime.pipeline_steps import (
    AGG_FILL,
    ORDER_LIMIT,
    WINDOW,
    StepRunner,
    hint_reading,
    parameters_for,
    pipeline_registry,
    where_reading,
    window_stage_readings,
)
from brutal_sql.runtime.registry import OperatorRegistry
from brutal_sql.runtime.value_model import Value
from brutal_sql.scoring.retrieve import Match

TOP_N_PER_GROUP = "top_n_per_group"
COMPARE_GROUP = "compare_group"
COMPARE_OVERALL = "compare_overall"
RATIO = "ratio"
UNION = "union"
STAGES = (
    "where",
    AGG_FILL,
    TOP_N_PER_GROUP,
    WINDOW,
    COMPARE_GROUP,
    ORDER_LIMIT,
    COMPARE_OVERALL,
    RATIO,
    UNION,
)
"""The operators in the order they are applied (rule 1)."""


@dataclass(frozen=True)
class _Plan:
    """Everything the stages read for one question."""

    question: str
    hints: tuple[Hint, ...]
    by_operator: dict[str, tuple[Hint, ...]]
    values: tuple[Value, ...]
    registry: OperatorRegistry
    runner: StepRunner

    def hints_for(self, operator: str) -> tuple[Hint, ...]:
        """Return the hints routed to the operator, in question order."""
        return self.by_operator.get(operator, ())


Stage = Callable[[_Plan, Version], list[Version]]
"""A stage: the versions one version becomes."""


def expand_candidates(
    question: str,
    matches: Sequence[Match],
    hints: Sequence[Hint],
    values: Sequence[Value],
    *,
    graph: Graph,
    limits: PipelineLimits | None = None,
    deeper: Sequence[Match] = (),
) -> list[Version]:
    """Return the versions of the matches the question's operators give.

    hints are read_hints(question), values extract_values(question, graph);
    matches are the retrieved top-k, best first. deeper are matches from
    below the top-k (pipeline_depth.deeper_matches): they go through every
    stage after the matches, but never into a UNION pair. limits defaults
    to PipelineLimits() (2 operators, 200 versions), for all versions
    together. Raises OperatorError if an argument has the wrong type; no
    message repeats the question.
    """
    limits = _checked_input(question, (matches, deeper), hints, values, graph, limits)
    registry = pipeline_registry(graph)
    plan = _Plan(
        question,
        tuple(hints),
        stage_hints(question, hints),
        tuple(values),
        registry,
        StepRunner(registry, limits),
    )
    expanded = [*matches, *deeper]
    found = (version for match in expanded for version in _expand_match(plan, match))
    unions = _union_versions(plan, matches)
    return strongest_distinct([found, unions], limits.max_runtime_versions)


def _expand_match(plan: _Plan, match: Match) -> list[Version]:
    """Return the runnable versions of one match, through every stage."""
    versions = [Version(candidate=match.candidate, bases=(match,))]
    for stage in (
        _where_stage,
        _agg_fill_stage,
        _hint_stage(TOP_N_PER_GROUP),
        _window_stage,
        _hint_stage(COMPARE_GROUP),
        _order_stage,
        _hint_stage(COMPARE_OVERALL),
        _hint_stage(RATIO),
    ):
        versions = [
            branched for version in versions for branched in stage(plan, version)
        ]
    return [version for version in versions if version.is_runnable]


def _where_stage(plan: _Plan, version: Version) -> list[Version]:
    """Branch the version by each WHERE step, one after the other.

    A value that filters the candidate's window value ("running total ...
    is more than 10") is the window's, so it is not a WHERE step.
    """
    versions = [version]
    steps = where_steps(plan.question, plan.values, plan.hints_for(WINDOW))
    claimed = _window_filters(plan, version)
    for step in steps:
        if any(value in claimed for value in step):
            continue
        reading = where_reading(step, plan.question)
        versions = [
            branched
            for found in versions
            for branched in plan.runner.branch(found, [reading])
        ]
    return versions


def _window_filters(plan: _Plan, version: Version) -> list[Value]:
    """Return the numbers the window operator takes as a filter on the
    version's candidate, for any window hint of the question."""
    operator = plan.registry.get(WINDOW)
    return [
        value
        for value in window_values(plan.values)
        for hint in plan.hints_for(WINDOW)
        if operator.applies_to(
            version.candidate,
            {"hint": hint, "question": plan.question, "value": value},
        )
    ]


def _agg_fill_stage(plan: _Plan, version: Version) -> list[Version]:
    """Return the version once per way AGG fill fills its {aggN} slots."""
    parameters = parameters_for(plan.question, plan.hints)
    return plan.runner.fill_aggregates(version, parameters, plan.hints_for(AGG_FILL))


def _hint_stage(operator: str) -> "Stage":
    """Return the stage that branches a version by the operator's hints."""

    def stage(plan: _Plan, version: Version) -> list[Version]:
        readings = [hint_reading(h, plan.question) for h in plan.hints_for(operator)]
        return plan.runner.branch(version, readings)

    return stage


def _window_stage(plan: _Plan, version: Version) -> list[Version]:
    """Branch the version by each window hint, without and with each number."""
    numbers = window_values(plan.values)
    readings = [
        reading
        for hint in plan.hints_for(WINDOW)
        for reading in window_stage_readings(hint, plan.question, numbers)
    ]
    return plan.runner.branch(version, readings)


def _order_stage(plan: _Plan, version: Version) -> list[Version]:
    """Branch by ORDER BY + LIMIT: the ordering AGG fill passed on, if any,
    otherwise the question's order_limit hints."""
    if version.order_hints:
        readings = [
            hint_reading(hint, plan.question, passes_order=True)
            for hint in version.order_hints
        ]
    else:
        readings = [hint_reading(h, plan.question) for h in plan.hints_for(ORDER_LIMIT)]
    return plan.runner.branch(version, readings)


def _union_versions(plan: _Plan, matches: Sequence[Match]) -> list[Version]:
    """Return a UNION version for each pair of matches the UNION applies to."""
    union_hints = plan.hints_for(UNION)
    if not union_hints:
        return []
    operator = plan.registry.get(UNION)
    if not isinstance(operator, UnionOperator):
        raise OperatorError("the 'union' operator must be a UnionOperator")
    by_id = {match.candidate.candidate_id: match for match in matches}
    candidates = [match.candidate for match in matches]
    versions = []
    for hint in union_hints:
        for first, second in union_pairs(operator, candidates, hint, plan.question):
            parameters = {"other": second, "hint": hint, "question": plan.question}
            built, values = operator.apply_with_values(first, parameters)
            bases = (by_id[first.candidate_id], by_id[second.candidate_id])
            step = Step(UNION, hint.words)
            versions.append(Version(built, bases, (step,), values))
    return versions


def _checked_input(
    question: object,
    match_lists: tuple[object, object],
    hints: object,
    values: object,
    graph: object,
    limits: object,
) -> PipelineLimits:
    """Return the limits after checking the type of every argument;
    match_lists is (matches, deeper)."""
    if not isinstance(question, str):
        raise OperatorError(f"question must be a string, got {type(question).__name__}")
    if not isinstance(graph, Graph):
        raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
    for name, items, kind in (
        ("matches", match_lists[0], Match),
        ("deeper", match_lists[1], Match),
        ("hints", hints, Hint),
        ("values", values, Value),
    ):
        if not isinstance(items, Sequence) or not all(
            isinstance(item, kind) for item in items
        ):
            raise OperatorError(f"{name} must be a sequence of {kind.__name__}")
    return _checked_limits(limits)


def _checked_limits(limits: object) -> PipelineLimits:
    """Return limits, or PipelineLimits() for None; raise OperatorError for
    anything else."""
    if limits is None:
        return PipelineLimits()
    if not isinstance(limits, PipelineLimits):
        raise OperatorError(
            f"limits must be PipelineLimits, got {type(limits).__name__}"
        )
    return limits
