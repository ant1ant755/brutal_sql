"""The records of the operator pipeline (M5.14): its limits, steps and versions.

A Version is one way to answer the question: a retrieved candidate (two for
a UNION) with the operators applied to it, in order. Each Step names the
operator and the words of the question that triggered it, so the answer can
explain itself (M5.15):

    Version(candidate "...+where+top_n_per_group",
            steps: where from "more than" "5",
                   top_n_per_group from "latest 2" "per customer",
            bound_values {"value1": 5, "value2": 2})

Values travel in bound_values and are only ever bound as query parameters.
No message here repeats a value or the question.
"""

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.scoring.retrieve import Match

logger = logging.getLogger(__name__)

AGG_FILL = "agg_fill"
"""AGG fill: never counted against max_operators (rule 2)."""
DEFAULT_MAX_OPERATORS = 2
DEFAULT_MAX_RUNTIME_VERSIONS = 200


@dataclass(frozen=True)
class PipelineLimits:
    """How far the pipeline may go for one question.

    max_operators: operators per version, AGG fill not counted.
    max_runtime_versions: versions per question; more are cut with a warning.
    Raises OperatorError unless both are whole numbers of at least 1.
    """

    max_operators: int = DEFAULT_MAX_OPERATORS
    max_runtime_versions: int = DEFAULT_MAX_RUNTIME_VERSIONS

    def __post_init__(self) -> None:
        for name in ("max_operators", "max_runtime_versions"):
            limit = getattr(self, name)
            if type(limit) is not int or limit < 1:
                raise OperatorError(f"{name} must be an int of at least 1")


@dataclass(frozen=True)
class Step:
    """One operator applied to a version, and the words that triggered it.

    variant tells one operator's versions apart, e.g. "max" for AGG fill;
    it is "" otherwise.
    """

    operator: str
    words: tuple[MatchedWords, ...]
    variant: str = ""

    @property
    def matched_text(self) -> tuple[str, ...]:
        """Return the triggering words as they appear in the question."""
        return tuple(matched.text for matched in self.words)


@dataclass(frozen=True)
class Version:
    """One candidate with the operators applied to it, in order.

    bases are the retrieved matches it was built from: one, or two for a
    UNION. bound_values maps each value slot id to its value (read-only).
    not_applicable names the operators the question asked for that were
    tried on this version and did not apply (rule 4), and missed_words the
    question's words of each such reading. order_hints are the orderings
    AGG fill passed on that are still to apply; a finished version has
    none.
    """

    candidate: Candidate
    bases: tuple[Match, ...]
    steps: tuple[Step, ...] = ()
    bound_values: Mapping[str, object] = field(
        default_factory=lambda: MappingProxyType({})
    )
    not_applicable: tuple[str, ...] = ()
    order_hints: tuple[Hint, ...] = ()
    missed_words: tuple[tuple[MatchedWords, ...], ...] = ()

    @property
    def covers_asked_words(self) -> bool:
        """True when every reading that did not apply had its words used by
        a step of this version (another reading of the same phrase applied).

        "latest 5 orders": top_n_per_group does not apply, but order_limit
        used "latest 5", so the phrase is covered. "customers who placed
        more than 1 order" with no WHERE step: "more than" is not covered.
        A reading with no words can never be covered.
        """
        used = self.used_words
        return all(
            words and any(_overlap(missed, step) for missed in words for step in used)
            for words in self.missed_words
        )

    @property
    def base(self) -> Match:
        """Return the first retrieved match the version was built from."""
        return self.bases[0]

    @property
    def operators(self) -> tuple[str, ...]:
        """Return the names of the operators applied, in order."""
        return tuple(step.operator for step in self.steps)

    @property
    def operator_count(self) -> int:
        """Return the number of operators applied, AGG fill not counted."""
        return sum(step.operator != AGG_FILL for step in self.steps)

    @property
    def used_words(self) -> tuple[MatchedWords, ...]:
        """Return every word span a step of this version used."""
        return tuple(words for step in self.steps for words in step.words)

    @property
    def is_runnable(self) -> bool:
        """True when no AGG slot is open, every value slot is bound and no
        ordering is still to apply."""
        candidate = self.candidate
        open_agg = any(slot.startswith("agg") for slot in candidate.slots)
        unbound = {slot.slot_id for slot in candidate.value_slots} - set(
            self.bound_values
        )
        return not open_agg and not unbound and not self.order_hints


def merge_values(
    earlier: Mapping[str, object], added: Mapping[str, object]
) -> Mapping[str, object]:
    """Return earlier's values plus added's, read-only.

    Raises OperatorError, naming slot ids only, if a slot is bound twice.
    """
    clash = sorted(set(earlier) & set(added))
    if clash:
        raise OperatorError(f"value slots bound twice: {clash!r}")
    return MappingProxyType({**earlier, **added})


def _overlap(first: MatchedWords, second: MatchedWords) -> bool:
    """True when two spans of the question share a character."""
    return first.start < second.end and second.start < first.end


def add_missed_words(
    missed: tuple[tuple[MatchedWords, ...], ...], words: tuple[MatchedWords, ...]
) -> tuple[tuple[MatchedWords, ...], ...]:
    """Return missed with the words of one more reading that did not apply."""
    return missed if words in missed else (*missed, words)


def add_not_applicable(names: tuple[str, ...], name: str) -> tuple[str, ...]:
    """Return names with name added once, keeping their order."""
    return names if name in names else (*names, name)


def strongest_distinct(
    sources: Iterable[Iterable[Version]], limit: int
) -> list[Version]:
    """Return the distinct versions of the sources, at most limit of them.

    Equal versions (same final SQL and bound values) are listed once, the
    first kept. With more than limit, the most fully applied are kept
    (strength_order) and a warning is logged (counts only). The kept
    versions stay in the order they were generated.
    """
    kept: dict[tuple[str, str], Version] = {}
    for source in sources:
        for version in source:
            kept.setdefault(version_key(version), version)
    found = list(kept.values())
    if len(found) <= limit:
        return found
    logger.warning(
        "operator pipeline: %d versions, more than %d; the weakest are cut",
        len(found),
        limit,
    )
    strongest = set(strength_order(found)[:limit])
    return [found[index] for index in sorted(strongest)]


def strength_order(versions: list[Version]) -> list[int]:
    """Return the indexes of versions, the most fully applied first.

    More operators first, then the better-ranked first match, then the
    order they were generated in.
    """
    return sorted(
        range(len(versions)),
        key=lambda index: (
            -versions[index].operator_count,
            -len(versions[index].steps),
            versions[index].base.rank,
            index,
        ),
    )


def version_key(version: Version) -> tuple[str, str]:
    """Return what makes two versions equal: final SQL and bound values.

    The candidate id is not enough: several operators write their reading
    (a comparison, a function, a direction) into the SQL only.
    """
    values = sorted((slot, repr(value)) for slot, value in version.bound_values.items())
    return version.candidate.sql_template, repr(values)
