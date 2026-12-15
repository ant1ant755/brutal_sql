"""The runtime operator interface (M5).

A runtime operator takes one retrieved candidate and returns a new one that
filters, sorts, ranks or compares its rows. Every operator shares this
interface, so a new operator is one class and the pipeline does not change:

* applies_to(candidate, parameters) says whether the operator can work on
  the candidate with these parameters, e.g. ORDER BY on a date needs a date
  column in the output, and a WHERE needs a column that fits the value.
* rewrite(candidate, parameters) returns the parts that change: the new SQL
  template, its slots and value slots, and the phrase the operator adds.
* apply(candidate, parameters) builds the new candidate. Its id is
  "<old id>+<operator name>", or "<old id>+<operator name>:<variant>" when
  one operator makes several versions of a candidate (e.g. AGG fill with
  SUM, AVG, MAX and MIN), so every version keeps a unique id. Its sentence
  is the old sentence plus the phrase, or the rewrite's own sentence when
  the operator rewords it. The input candidate is never changed, and no SQL
  is executed.
* apply_with_values(candidate, parameters) also returns the values to bind
  for the value slots the operator filled, e.g. {"value1": 100}, taken from
  the same rewrite, so they always belong to the new candidate.

An operator over two candidates (UNION, M5.13) takes the second one in its
parameters, e.g. {"other": candidate}.
"""

import dataclasses
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass

from brutal_sql.candidates import Candidate, CandidateError
from brutal_sql.graph import ValueSlot

FULL_STOP = "."
OPERATOR_NAME = re.compile(r"[a-z][a-z0-9_]*")
"""An operator name: lowercase words joined by "_". It goes into candidate ids."""
VARIANT = re.compile(r"[a-z0-9_]+")
"""A variant tag, e.g. "avg", that tells one operator's versions apart in ids."""

OperatorParameters = Mapping[str, object]
"""An operator's parameters, read from the question's hints (M5.02)."""


class OperatorError(CandidateError):
    """Raised when an operator is not valid or cannot be applied."""


@dataclass(frozen=True)
class Rewrite:
    """The parts of a candidate an operator changes.

    phrase is "" when the operator adds no words to the sentence.
    output_columns is None when the SELECT's columns stay the same.
    sentence is None to keep the old sentence (plus the phrase); a string
    replaces the old sentence, and the phrase is then added to it.
    variant is "" for an operator that makes one version of a candidate;
    otherwise a tag such as "avg" that goes into the new id.
    bound_values pairs value slot ids of value_slots with the value to bind
    as a query parameter; it is never written into the SQL.
    Raises OperatorError if sentence is blank, variant is not a tag, or
    bound_values names a slot that is not in value_slots (or twice).
    """

    sql_template: str
    slots: tuple[str, ...]
    value_slots: tuple[ValueSlot, ...]
    phrase: str
    output_columns: tuple[str, ...] | None = None
    sentence: str | None = None
    variant: str = ""
    bound_values: tuple[tuple[str, object], ...] = ()

    def __post_init__(self) -> None:
        if self.sentence is not None and (
            not isinstance(self.sentence, str) or not self.sentence.strip()
        ):
            raise OperatorError(
                f"sentence must be None or a non-empty string, got {self.sentence!r}"
            )
        if self.variant != "" and (
            not isinstance(self.variant, str) or not VARIANT.fullmatch(self.variant)
        ):
            raise OperatorError(
                f"variant must be lowercase letters, digits or '_', got "
                f"{self.variant!r}"
            )
        _require_bound_slots(self.bound_values, self.value_slots)


def _require_bound_slots(
    bound_values: object, value_slots: tuple[ValueSlot, ...]
) -> None:
    """Raise OperatorError unless bound_values pairs distinct known slot ids.

    The message names slot ids only, never a value.
    """
    if not isinstance(bound_values, tuple) or not all(
        isinstance(pair, tuple) and len(pair) == 2 for pair in bound_values
    ):
        raise OperatorError("bound_values must be a tuple of (slot id, value) pairs")
    named = [slot_id for slot_id, _ in bound_values]
    known = {slot.slot_id for slot in value_slots}
    if len(set(named)) != len(named) or not set(named) <= known:
        raise OperatorError(
            f"bound_values must name distinct value slots of {sorted(known)!r}"
        )


def extend_sentence(sentence: str, phrase: str) -> str:
    """Return sentence with ", <phrase>" added before its full stop.

    "customer placed orders." + "latest 3 per customer" gives
    "customer placed orders, latest 3 per customer." An empty phrase keeps
    the sentence as it is. Raises OperatorError if phrase is not a string.
    """
    if not isinstance(phrase, str):
        raise OperatorError(f"phrase must be a string, got {phrase!r}")
    if not phrase.strip():
        return sentence
    stem = sentence.rstrip().removesuffix(FULL_STOP).rstrip()
    return f"{stem}, {phrase.strip()}{FULL_STOP}"


class Operator(ABC):
    """One runtime operator: a name, when it applies, and how it rewrites.

    Subclasses set name (lowercase words joined by "_") and implement
    applies_to and rewrite; apply builds the new candidate from them.
    """

    name: str = ""

    @abstractmethod
    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if this operator can work on the candidate and parameters."""

    @abstractmethod
    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the new SQL, slots, value slots and phrase for the candidate."""

    def apply(self, candidate: Candidate, parameters: OperatorParameters) -> Candidate:
        """Return a new candidate with this operator applied to the given one.

        Raises OperatorError if the candidate is not a Candidate, parameters
        is not a mapping, the operator does not apply to the candidate, its
        name is not valid, or the rewrite does not give a valid candidate.
        """
        return self.apply_with_values(candidate, parameters)[0]

    def _apply_checked(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> Candidate:
        """Apply the operator to a candidate it is known to apply to.

        The registry calls this after its own applies_to check, so the check
        runs once.
        """
        return self._build(candidate, self._checked_rewrite(candidate, parameters))

    def apply_with_values(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> tuple[Candidate, dict[str, object]]:
        """Return the new candidate and the values to bind for its filled slots.

        The values come from the same rewrite as the candidate, e.g.
        (candidate with {value1}, {"value1": 100}), ready for fill_candidate.
        Raises OperatorError as apply does.
        """
        require_operator_input(candidate, parameters)
        if not self.applies_to(candidate, parameters):
            raise OperatorError(
                f"operator {self.name!r} does not apply to {candidate.candidate_id!r}"
            )
        rewrite = self._checked_rewrite(candidate, parameters)
        return self._build(candidate, rewrite), dict(rewrite.bound_values)

    def _checked_rewrite(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> Rewrite:
        """Return the operator's rewrite, after checking its name and type."""
        require_operator_name(self.name)
        rewrite = self.rewrite(candidate, parameters)
        if not isinstance(rewrite, Rewrite):
            raise OperatorError(
                f"operator {self.name!r} must return a Rewrite, got {rewrite!r}"
            )
        return rewrite

    def _build(self, candidate: Candidate, rewrite: Rewrite) -> Candidate:
        """Return the input candidate with the rewrite and the new id applied."""
        output_columns = rewrite.output_columns
        if output_columns is None:
            output_columns = candidate.output_columns
        sentence = extend_sentence(
            rewrite.sentence or candidate.sentence, rewrite.phrase
        )
        try:
            return dataclasses.replace(
                candidate,
                candidate_id=self._new_id(candidate, rewrite),
                sentence=sentence,
                sql_template=rewrite.sql_template,
                slots=rewrite.slots,
                value_slots=rewrite.value_slots,
                output_columns=output_columns,
            )
        except CandidateError as error:
            raise OperatorError(
                f"operator {self.name!r} gave an invalid candidate: {error}"
            ) from error

    def _new_id(self, candidate: Candidate, rewrite: Rewrite) -> str:
        """Return "<old id>+<name>", with ":<variant>" when the rewrite has one."""
        new_id = f"{candidate.candidate_id}+{self.name}"
        return f"{new_id}:{rewrite.variant}" if rewrite.variant else new_id


def require_operator_name(name: object) -> None:
    """Raise OperatorError unless name is lowercase words joined by "_"."""
    if not isinstance(name, str) or not OPERATOR_NAME.fullmatch(name):
        raise OperatorError(
            f"operator name must be lowercase words joined by '_', got {name!r}"
        )


def require_operator_input(candidate: object, parameters: object) -> None:
    """Raise OperatorError unless candidate is a Candidate and parameters a map."""
    if not isinstance(candidate, Candidate):
        raise OperatorError(f"expected a Candidate, got {candidate!r}")
    if not isinstance(parameters, Mapping):
        raise OperatorError(f"parameters must be a mapping, got {parameters!r}")
