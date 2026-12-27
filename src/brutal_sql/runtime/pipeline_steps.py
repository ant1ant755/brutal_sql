"""One stage of the operator pipeline: keep a version and branch it (M5.14).

At each stage a version is kept as it is, and branched once for every
reading of the question that applies to it, so each operator gives "one
version with it, one without" (rule 3), and an ambiguous hint ("the most")
gives one version per operator it could mean:

    branch(version, [order_limit "the most", compare_overall "the most"])
    -> [version, version+order_limit]       (compare_overall not applicable)

A reading is never tried when its words overlap words a step of the version
already used, so one phrase never drives two operators in one version, and
nothing is tried once a version has max_operators operators. A reading that
is tried and does not apply is listed in the version's not_applicable.
"""

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError, OperatorParameters
from brutal_sql.runtime.operators.agg_fill import AggFillOperator, AggFillVersion
from brutal_sql.runtime.operators.compare_group import CompareGroupOperator
from brutal_sql.runtime.operators.compare_overall import CompareOverallOperator
from brutal_sql.runtime.operators.order_limit import OrderLimitOperator
from brutal_sql.runtime.operators.ratio import RatioOperator
from brutal_sql.runtime.operators.top_n_per_group import TopNPerGroupOperator
from brutal_sql.runtime.operators.union import UnionOperator
from brutal_sql.runtime.operators.where import WhereOperator
from brutal_sql.runtime.operators.window import WindowOperator
from brutal_sql.runtime.operators.window_day_gap import (
    DAY_GAP,
    DayGapForm,
    day_gap_form,
)
from brutal_sql.runtime.pipeline_hints import value_words
from brutal_sql.runtime.pipeline_model import (
    AGG_FILL,
    PipelineLimits,
    Step,
    Version,
    add_not_applicable,
    merge_values,
)
from brutal_sql.runtime.registry import OperatorRegistry
from brutal_sql.runtime.value_model import Value, overlaps

WHERE = "where"
WINDOW = "window"
ORDER_LIMIT = "order_limit"


@dataclass(frozen=True)
class Reading:
    """One way to apply an operator: its parameters and triggering words.

    parameter_sets holds one parameter mapping per application; all of them
    must apply, in order (a "between" range is two WHERE filters).
    passes_order marks an ordering AGG fill passed on: it may reuse words,
    and applying it completes the version.
    """

    operator: str
    parameter_sets: tuple[OperatorParameters, ...]
    words: tuple[MatchedWords, ...]
    passes_order: bool = False


def hint_reading(hint: Hint, question: str, passes_order: bool = False) -> Reading:
    """Return the reading of a hint: {"hint", "question"} and the hint's words."""
    parameters = {"hint": hint, "question": question}
    return Reading(hint.operator, (parameters,), hint.words, passes_order)


def where_reading(step: tuple[Value, ...], question: str) -> Reading:
    """Return the WHERE reading of one value, or of the two ends of a range."""
    parameter_sets = tuple({"value": value, "question": question} for value in step)
    return Reading(WHERE, parameter_sets, unique_words(step))


def window_readings(
    hint: Hint, question: str, values: Sequence[Value]
) -> list[Reading]:
    """Return the window hint's reading without a value, then with each value."""
    plain = hint_reading(hint, question)
    filtered = [
        Reading(
            WINDOW,
            ({"hint": hint, "question": question, "value": value},),
            (*hint.words, *value_words(value)),
        )
        for value in values
    ]
    return [plain, *filtered]


def window_stage_readings(
    hint: Hint, question: str, values: Sequence[Value]
) -> list[Reading]:
    """Return window_readings of the numbers outside a day-gap form, then one
    "day_gap" reading per number inside one ("more than 30 days after the
    previous order", ANT-122): such a number is never a plain "value"."""
    forms = [form for value in values if (form := day_gap_form(question, value))]
    in_form = [form.value for form in forms]
    outside = [value for value in values if value not in in_form]
    gaps = [_day_gap_reading(hint, question, form) for form in forms]
    return window_readings(hint, question, outside) + gaps


def window_stage_readings_of(
    registry: OperatorRegistry,
    hints: Sequence[Hint],
    question: str,
    values: Sequence[Value],
) -> list[Reading]:
    """Return window_stage_readings of each hint whose "previous" is not
    followed by a word that names nothing ("previous holiday", ANT-133):
    such a hint gets no reading, so no version covers it.

    Raises OperatorError if the registry's window operator cannot tell
    (has no hint_names_a_row method).
    """
    names_a_row = getattr(registry.get(WINDOW), "hint_names_a_row", None)
    if not callable(names_a_row):
        raise OperatorError("the 'window' operator must have hint_names_a_row")
    return [
        reading
        for hint in hints
        if names_a_row(hint, question)
        for reading in window_stage_readings(hint, question, values)
    ]


def _day_gap_reading(hint: Hint, question: str, form: DayGapForm) -> Reading:
    """Return the "day_gap" reading of form: its words and the hint's."""
    parameters = {"hint": hint, "question": question, DAY_GAP: form.value}
    spans = {*hint.words, *form.words}
    words = tuple(sorted(spans, key=lambda found: (found.start, found.end)))
    return Reading(WINDOW, (parameters,), words)


def unique_words(values: Sequence[Value]) -> tuple[MatchedWords, ...]:
    """Return the words of the values, each span once, in question order."""
    spans = {words for value in values for words in value_words(value)}
    return tuple(sorted(spans, key=lambda words: (words.start, words.end)))


class StepRunner:
    """Branch versions by readings, within the limits, for one question."""

    def __init__(self, registry: OperatorRegistry, limits: PipelineLimits) -> None:
        """Keep the operators by name and the limits."""
        self._registry = registry
        self._limits = limits

    def branch(self, version: Version, readings: Sequence[Reading]) -> list[Version]:
        """Return the version, then one version per reading that applies."""
        if version.operator_count >= self._limits.max_operators:
            return [version]
        branched: list[Version] = []
        missing = version.not_applicable
        for reading in readings:
            if not reading.passes_order and _overlaps_used(reading, version):
                continue
            applied = self._apply(version, reading)
            if applied is None:
                missing = add_not_applicable(missing, reading.operator)
            else:
                branched.append(applied)
        return [
            dataclasses.replace(found, not_applicable=missing)
            for found in (version, *branched)
        ]

    def _apply(self, version: Version, reading: Reading) -> Version | None:
        """Return the version with the reading applied, or None if it does not
        apply (every application of the reading must apply)."""
        candidate, values = version.candidate, version.bound_values
        for parameters in reading.parameter_sets:
            found = self._registry.apply_with_values_if_applicable(
                reading.operator, candidate, parameters
            )
            if found is None:
                return None
            candidate, values = found[0], merge_values(values, found[1])
        step = Step(reading.operator, reading.words)
        order_hints = () if reading.passes_order else version.order_hints
        return dataclasses.replace(
            version,
            candidate=candidate,
            bound_values=values,
            steps=(*version.steps, step),
            order_hints=order_hints,
        )

    def fill_aggregates(
        self,
        version: Version,
        parameters: OperatorParameters,
        agg_hints: Sequence[Hint],
    ) -> list[Version]:
        """Return one version per way AGG fill fills the {aggN} slots.

        A version with no AGG slot is kept as it is. When AGG fill gives no
        version, the slot stays open and the version is listed with AGG fill
        not applicable (it is not runnable, so it is never returned).
        """
        if not has_agg_slot(version.candidate):
            return [version]
        operator = self._registry.get(AGG_FILL)
        if not isinstance(operator, AggFillOperator):
            raise OperatorError("the 'agg_fill' operator must be an AggFillOperator")
        built = operator.apply_all(version.candidate, parameters)
        if not built:
            missing = add_not_applicable(version.not_applicable, AGG_FILL)
            return [dataclasses.replace(version, not_applicable=missing)]
        return [
            _filled(version, candidate, found, agg_hints) for candidate, found in built
        ]


def _filled(
    version: Version,
    candidate: Candidate,
    found: AggFillVersion,
    agg_hints: Sequence[Hint],
) -> Version:
    """Return the version with AGG fill's candidate and its ordering to pass on."""
    words = agg_words(found, agg_hints)
    return dataclasses.replace(
        version,
        candidate=candidate,
        steps=(*version.steps, Step(AGG_FILL, words, found.variant)),
        order_hints=found.order_hints,
    )


def agg_words(
    found: AggFillVersion, agg_hints: Sequence[Hint]
) -> tuple[MatchedWords, ...]:
    """Return the words of the agg_fill hints whose function the version uses.

    A slot expanded without a hint ("aggregate of total amount" asked for
    with no function word) has no words.
    """
    functions = set(found.functions.values())
    spans = {
        words
        for hint in agg_hints
        if hint.parameters.get("function") in functions
        for words in hint.words
    }
    return tuple(sorted(spans, key=lambda words: (words.start, words.end)))


def has_agg_slot(candidate: Candidate) -> bool:
    """Return True if the candidate still has an {aggN} slot."""
    return any(slot.startswith("agg") for slot in candidate.slots)


def _overlaps_used(reading: Reading, version: Version) -> bool:
    """Return True if the reading's words overlap words the version used."""
    return any(
        overlaps(words, used) for words in reading.words for used in version.used_words
    )


def parameters_for(question: str, hints: Sequence[Hint]) -> Mapping[str, object]:
    """Return AGG fill's parameters: the question and its hints."""
    return {"question": question, "hints": list(hints)}


OPERATOR_CLASSES = (
    WhereOperator,
    AggFillOperator,
    TopNPerGroupOperator,
    WindowOperator,
    CompareGroupOperator,
    OrderLimitOperator,
    CompareOverallOperator,
    RatioOperator,
    UnionOperator,
)


def pipeline_registry(graph: Graph) -> OperatorRegistry:
    """Return a registry with every runtime operator, in stage order."""
    registry = OperatorRegistry()
    for operator_class in OPERATOR_CLASSES:
        registry.register(operator_class(graph))
    return registry
