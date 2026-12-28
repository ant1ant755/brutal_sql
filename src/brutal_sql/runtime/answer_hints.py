"""Hints and a reason for a question that cannot be answered (M5.16).

When no version fits a question, the answer is cannot_answer: never a
guess. closest_matches keeps the best scored versions as hints, each with
its sentence, re-scored score and trail; a hint holds no SQL, so a refused
version can never be run from the hint list. refusal_reason says in one
short line why the question was refused, naming the cause that actually
refused it (checked in a fixed order), then the closest sentence:

    no candidate above 0.3 (best 0.08); closest: customer, orders placed.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from brutal_sql.runtime.answer import (
    AnswerError,
    ScoredVersion,
    negation_meets_exists,
)
from brutal_sql.runtime.answer_exists import CONTRADICTS, FITS, NAMED
from brutal_sql.runtime.answer_groups import drops_grouping
from brutal_sql.runtime.answer_totals import AskedTotal, drops_total
from brutal_sql.runtime.answer_trail import Trail, build_trail
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.pipeline_model import AGG_FILL, Version
from brutal_sql.runtime.value_model import Value, ValueKind

DEFAULT_HINT_COUNT = 3
"""How many closest versions a cannot_answer answer keeps as hints."""


@dataclass(frozen=True)
class ClosestMatch:
    """A hint of a refused question: a version's sentence, score and trail."""

    sentence: str
    score: float
    trail: Trail


@dataclass(frozen=True)
class RefusalFacts:
    """What refusal_reason reads: the scores, versions and question parts.

    best_score is the best retrieval score (None with no match); scored
    comes best first, as score_versions returns it; unclear is True when
    the question has an unclear negation (values.plain_question); exists
    is answer_exists.exists_fit of the best version: "fits", "named" (a
    negated comparison may then meet its EXISTS) or "contradicts"; groups
    are the question's "per <group>" phrases (answer_groups, ANT-130);
    totals its "total <column>" phrases (answer_totals, ANT-134);
    other_groups the subject table of a counted question when the best
    version groups by other rows (answer_counted, ANT-134), else None.
    """

    best_score: float | None
    min_score: float
    scored: Sequence[ScoredVersion]
    hints: Sequence[Hint]
    values: Sequence[Value]
    unclear: bool = False
    exists: str = FITS
    groups: tuple[str, ...] = ()
    totals: tuple[AskedTotal, ...] = ()
    other_groups: str | None = None


def closest_matches(
    scored: Sequence[ScoredVersion], count: int = DEFAULT_HINT_COUNT
) -> tuple[ClosestMatch, ...]:
    """Return the first count scored versions with distinct sentences as hints.

    scored comes best first; fewer versions give fewer hints and none give
    (). Raises AnswerError if scored is not a sequence of ScoredVersions or
    count is not an integer of at least 1.
    """
    _require_scored(scored)
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise AnswerError("count must be an integer of at least 1")
    closest: list[ClosestMatch] = []
    for item in scored:
        if len(closest) == count:
            break
        if all(match.sentence != item.sentence for match in closest):
            trail = build_trail(item.version, item.score)
            closest.append(ClosestMatch(item.sentence, item.score, trail))
    return tuple(closest)


def refusal_reason(facts: RefusalFacts) -> str:
    """Return why the question of facts cannot be answered, in one line.

    The first cause that holds is named: retrieval below min_score, no
    runnable version, the best version below min_score after re-scoring,
    an unclear negation, a negated comparison met by an EXISTS the
    question does not name, an asked phrase left unused, a "per <group>"
    answered by one ungrouped number, a "total <column>" whose column is
    never summed, a counted question grouped by other rows than its
    subject's, a number left unused, then an
    [NOT] EXISTS that contradicts the question's negation.
    "; closest: <sentence>" follows when there is a version. Raises
    AnswerError if facts is not RefusalFacts or none of these causes holds
    (the answer is no refusal).
    """
    if not isinstance(facts, RefusalFacts):
        raise AnswerError("refusal_reason needs RefusalFacts")
    _require_scored(facts.scored)
    cause = _score_cause(facts) or _question_cause(facts)
    if cause is None:
        raise AnswerError("no refusal cause holds for this answer")
    if facts.scored:
        return f"{cause}; closest: {facts.scored[0].sentence}"
    return cause


def _score_cause(facts: RefusalFacts) -> str | None:
    """Return the retrieval, no-version or re-scoring cause, or None."""
    limit = f"{facts.min_score:g}"
    if facts.best_score is None or facts.best_score < facts.min_score:
        best = "none" if facts.best_score is None else _below(facts.best_score)
        return f"no candidate above {limit} (best {best})"
    if not facts.scored:
        return "no runnable version of the retrieved candidates"
    if facts.scored[0].score < facts.min_score:
        return (
            f"no version above {limit} after re-scoring "
            f"(best {_below(facts.scored[0].score)})"
        )
    return None


def _question_cause(facts: RefusalFacts) -> str | None:
    """Return the cause the best version leaves in the question, or None."""
    version = facts.scored[0].version
    if facts.unclear:
        return "the question has a negation whose comparison is unclear"
    named = facts.exists == NAMED
    if not named and negation_meets_exists(version, facts.hints):
        return "the closest version meets the negated comparison with EXISTS"
    unused = _unused_phrase_cause(version, facts)
    if unused:
        return unused
    numbers = unused_numbers(version, facts.values)
    if numbers:
        noun = "number" if len(numbers) == 1 else "numbers"
        return f"the closest version leaves the {noun} {_quoted(numbers)} unused"
    if facts.exists == CONTRADICTS:
        return "no version's [NOT] EXISTS fits the negation of the question"
    return None


def _unused_phrase_cause(version: Version, facts: RefusalFacts) -> str | None:
    """Return the cause when version leaves an asked phrase unused, or
    answers a "per <group>" question with one ungrouped number; else None."""
    phrases = unused_hint_words(version, facts.hints)
    if phrases:
        return "the closest version leaves " + _quoted(phrases) + " unused"
    if drops_grouping(version, facts.groups):
        return (
            "the closest version leaves " + _quoted(facts.groups) + " unused: "
            "it is one number for all rows"
        )
    if drops_total(version, facts.totals):
        phrases = tuple(total.phrase for total in facts.totals)
        return f"the closest version sums no column of {_quoted(phrases)}"
    if facts.other_groups is not None:
        return f"the closest version's groups are not rows of {facts.other_groups!r}"
    return None


def unused_hint_words(version: Version, hints: Sequence[Hint]) -> tuple[str, ...]:
    """Return the words of every hint span (AGG fill aside) no step of
    version used, in question order: what covers_hints finds missing.

    Raises AnswerError if version is not a Version or hints is not a
    sequence of Hints.
    """
    if not isinstance(version, Version):
        raise AnswerError("unused_hint_words needs a Version")
    if not isinstance(hints, Sequence) or not all(
        isinstance(hint, Hint) for hint in hints
    ):
        raise AnswerError("hints must be a sequence of Hint")
    spans = {
        (span.start, span.text)
        for hint in hints
        if hint.operator != AGG_FILL
        for span in hint.words
        if not _is_used(span, version.used_words)
    }
    return tuple(text for _, text in sorted(spans))


def unused_numbers(version: Version, values: Sequence[Value]) -> tuple[str, ...]:
    """Return the words of every number of the question no step of version
    used, in question order: what covers_values finds missing.

    Raises AnswerError if version is not a Version or values is not a
    sequence of Values.
    """
    if not isinstance(version, Version):
        raise AnswerError("unused_numbers needs a Version")
    if not isinstance(values, Sequence) or not all(
        isinstance(value, Value) for value in values
    ):
        raise AnswerError("values must be a sequence of Value")
    spans = {
        (value.words.start, value.words.text)
        for value in values
        if value.kind is ValueKind.NUMBER
        and not _is_used(value.words, version.used_words)
    }
    return tuple(text for _, text in sorted(spans))


def _is_used(span: MatchedWords, used: Sequence[MatchedWords]) -> bool:
    """True when span shares a character with a span some step used."""
    return any(span.start < step.end and step.start < span.end for step in used)


def _below(score: float) -> str:
    """Return score with 2 decimals, rounded down so a score just under the
    threshold never reads as reaching it (0.2996 gives "0.29", 0.29 stays "0.29")."""
    return f"{math.floor(score * 100 + 1e-9) / 100:.2f}"


def _quoted(words: Sequence[str]) -> str:
    """Return the words quoted and joined: '"latest 2", "per customer"'."""
    return ", ".join(f'"{text}"' for text in words)


def _require_scored(scored: object) -> None:
    if not isinstance(scored, Sequence) or not all(
        isinstance(item, ScoredVersion) for item in scored
    ):
        raise AnswerError("scored must be a sequence of ScoredVersion")
