"""The AGG fill operator: pick SUM, AVG, MIN or MAX for each {aggN} (M5.06).

    "total amount per country" on
        SELECT "customer"."country", {agg1}("orders"."total_amount") AS "agg1"
    -> SELECT "customer"."country", SUM("orders"."total_amount") AS "agg1"
       sentence "..., total of total amount, by country."

Each slot's function comes from the question's agg_fill hints (agg_choice.py).
A slot with no fitting hint is expanded to SUM, AVG, MIN and MAX; at most
MAX_EXPANDED_SLOTS slots are expanded (16 versions), and with more the
operator does not apply rather than guess.

One application gives one version, so versions(candidate, parameters) lists
them and apply_all applies each. applies_to is True only when the parameters
give exactly one version: every slot hinted, or an explicit "functions"
parameter ({"agg1": "SUM"}). Each version's id ends in "+agg_fill:<variant>",
the functions in slot order ("avg_sum"). A superlative that ranks the rows
("which customer spent the most") fills SUM and passes an order_limit hint
on in AggFillVersion.order_hints, for M5.07.

Parameters: "question" (str), "hints" (Hint list; defaults to the question's
hints) and "functions". The SQL is filled with fill_agg_slots, so only SUM,
AVG, MIN or MAX ever reach it.
"""

import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint, read_hints
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
    require_operator_name,
)
from brutal_sql.runtime.operators.agg_choice import SlotChoice, choose_functions
from brutal_sql.runtime.operators.agg_slots import (
    AggSlotColumn,
    agg_slot_columns,
    rename_aggregates,
)
from brutal_sql.sql import AGG_FUNCTIONS, SqlBuildError, fill_agg_slots

MAX_EXPANDED_SLOTS = 2
GROUP_BY_LINE = re.compile(r"^GROUP BY ", re.MULTILINE)


@dataclass(frozen=True)
class AggFillVersion:
    """One way to fill a candidate's AGG slots.

    functions maps each slot id to SUM, AVG, MIN or MAX (read-only). variant
    is the id tag, e.g. "avg_sum". order_hints are the order_limit hints a
    superlative passed on (M5.07), each with a "sort_column" when the slot
    is an output column.
    """

    functions: Mapping[str, str]
    variant: str
    order_hints: tuple[Hint, ...] = ()


class AggFillOperator(Operator):
    """Fill each {aggN} of a candidate with the function the question asks for."""

    name = "agg_fill"

    def __init__(self, graph: Graph) -> None:
        """Keep the graph the slot columns' words come from.

        Raises OperatorError if graph is not a Graph.
        """
        if not isinstance(graph, Graph):
            raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
        self._graph = graph

    def versions(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> tuple[AggFillVersion, ...]:
        """Return every version of the candidate the parameters allow.

        Returns () when the candidate has no AGG slot, a slot whose column
        cannot be read, or more than MAX_EXPANDED_SLOTS expanded slots.
        Raises OperatorError if a parameter has the wrong type or names a
        function other than SUM, AVG, MIN or MAX.
        """
        require_operator_input(candidate, parameters)
        slots = self._slots(candidate)
        if not slots:
            return ()
        functions = read_functions(parameters, slots)
        if functions is not None:
            return (make_version(functions),)
        question, hints = read_question_and_hints(parameters)
        choices = choose_functions(slots, question, hints, ranks_rows(candidate))
        if sum(choice.is_expanded for choice in choices) > MAX_EXPANDED_SLOTS:
            return ()
        return expand_versions(choices)

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if the parameters give exactly one version."""
        return len(self.versions(candidate, parameters)) == 1

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the filled SQL, the slots left and the reworded sentence.

        Raises OperatorError unless the parameters give exactly one version.
        """
        found = self.versions(candidate, parameters)
        if len(found) != 1:
            raise OperatorError(
                f"operator 'agg_fill' gives {len(found)} versions of "
                f"{candidate.candidate_id!r}; use apply_all or pass 'functions'"
            )
        return self._rewrite_for(candidate, found[0])

    def apply_all(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> tuple[tuple[Candidate, AggFillVersion], ...]:
        """Return each version of the candidate, with the version it is.

        Returns () when versions does; raises OperatorError as it does.
        """
        require_operator_name(self.name)
        built = []
        for version in self.versions(candidate, parameters):
            rewrite = self._rewrite_for(candidate, version)
            built.append((self._build(candidate, rewrite), version))
        return tuple(built)

    def _slots(self, candidate: Candidate) -> tuple[AggSlotColumn, ...]:
        """Return the candidate's AGG slots, or () if any cannot be read."""
        slots = agg_slot_columns(self._graph, candidate)
        listed = {slot for slot in candidate.slots if slot.startswith("agg")}
        return slots if {slot.slot_id for slot in slots} == listed else ()

    def _rewrite_for(self, candidate: Candidate, version: AggFillVersion) -> Rewrite:
        """Return the rewrite that fills the candidate's slots as version says."""
        try:
            sql = fill_agg_slots(candidate.sql_template, version.functions)
        except SqlBuildError as error:
            raise OperatorError(f"cannot fill the AGG slots: {error}") from error
        sentence = rename_aggregates(
            candidate.sentence, self._slots(candidate), version.functions
        )
        return Rewrite(
            sql_template=sql,
            slots=tuple(slot for slot in candidate.slots if not slot.startswith("agg")),
            value_slots=candidate.value_slots,
            phrase="",
            sentence=sentence,
            variant=version.variant,
        )


def ranks_rows(candidate: Candidate) -> bool:
    """Return True unless the candidate is a single-row aggregation."""
    return not candidate.is_aggregation or bool(
        GROUP_BY_LINE.search(candidate.sql_template)
    )


def make_version(
    functions: Mapping[str, str], order_hints: tuple[Hint, ...] = ()
) -> AggFillVersion:
    """Return the version for functions, its variant in slot-number order."""
    ordered = sorted(functions, key=lambda slot_id: int(slot_id[3:]))
    variant = "_".join(functions[slot_id].lower() for slot_id in ordered)
    return AggFillVersion(MappingProxyType(dict(functions)), variant, order_hints)


def expand_versions(choices: Sequence[SlotChoice]) -> tuple[AggFillVersion, ...]:
    """Return one version per combination of the slots' functions."""
    order_hints = tuple(
        choice.order_hint for choice in choices if choice.order_hint is not None
    )
    combinations = itertools.product(*(choice.functions for choice in choices))
    return tuple(
        make_version(
            {choice.slot_id: function for choice, function in zip(choices, picked)},
            order_hints,
        )
        for picked in combinations
    )


def read_functions(
    parameters: OperatorParameters, slots: Sequence[AggSlotColumn]
) -> dict[str, str] | None:
    """Return the "functions" parameter checked against the slots, or None.

    Raises OperatorError, naming slot ids and types only, unless it maps
    exactly the slots' ids to SUM, AVG, MIN or MAX.
    """
    functions = parameters.get("functions")
    if functions is None:
        return None
    if not isinstance(functions, Mapping):
        raise OperatorError(
            f"'functions' must be a mapping, got {type(functions).__name__}"
        )
    expected = sorted(slot.slot_id for slot in slots)
    if sorted(functions) != expected:
        raise OperatorError(f"'functions' must name exactly the slots {expected!r}")
    for slot_id, function in functions.items():
        if type(function) is not str or function not in AGG_FUNCTIONS:
            raise OperatorError(f"slot {slot_id} must be SUM, AVG, MIN or MAX")
    return dict(functions)


def read_question_and_hints(
    parameters: OperatorParameters,
) -> tuple[str | None, tuple[Hint, ...]]:
    """Return the "question" and "hints" parameters.

    hints defaults to the question's hints (read_hints), or () without a
    question. Raises OperatorError, naming types only, for a wrong type.
    """
    question = parameters.get("question")
    if question is not None and not isinstance(question, str):
        raise OperatorError(
            f"'question' must be a string, got {type(question).__name__}"
        )
    hints = parameters.get("hints")
    if hints is None:
        return question, tuple(read_hints(question)) if question else ()
    if isinstance(hints, (str, bytes)) or not isinstance(hints, Sequence):
        raise OperatorError(f"'hints' must be a sequence, got {type(hints).__name__}")
    if not all(isinstance(hint, Hint) for hint in hints):
        raise OperatorError("'hints' must hold Hint objects only")
    return question, tuple(hints)
