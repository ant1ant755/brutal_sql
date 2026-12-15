"""Read hints from a question: which operators it asks for (M5.02).

read_hints runs the hint rules (hint_rules.json) over the question. Each
hint names an operator, its parameters and the words that triggered it, with
their character positions, so a result is easy to explain and to debug:

    read_hints("Top 3 products by total sales per category")
    -> limit {n: 3} and top_n_per_group {n: 3} from "Top 3",
       agg_fill {function: SUM} from "total",
       partition_by {group: "category"} from "per category"

A match that lies strictly inside a longer match is dropped, so "running
total" is a running total and not also a SUM, and "first 3" is a top 3 and
not also the earliest row. Matches that only partly overlap are all kept.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from brutal_sql.runtime.hint_rules import (
    NUMBER_WORDS,
    PLACEHOLDER,
    HintRule,
    load_hint_rules,
)
from brutal_sql.runtime.operator import OperatorError, OperatorParameters


@dataclass(frozen=True)
class MatchedWords:
    """Words of the question that triggered a hint: question[start:end]."""

    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Hint:
    """One operator the question asks for, with its parameters and evidence.

    parameters is read-only and goes straight to the operator. words lists
    every place in the question that triggered the hint, in order. rule is
    the name of the hint rule that matched.
    """

    operator: str
    parameters: OperatorParameters
    words: tuple[MatchedWords, ...]
    rule: str

    @property
    def matched_text(self) -> tuple[str, ...]:
        """Return the matched words as they appear in the question."""
        return tuple(matched.text for matched in self.words)


@dataclass(frozen=True)
class _Match:
    """One phrase of one rule found in the question."""

    rule: HintRule
    words: MatchedWords
    values: Mapping[str, str]


def read_hints(question: str, rules: Sequence[HintRule] | None = None) -> list[Hint]:
    """Return the hints in a question, ordered by where they first appear.

    rules defaults to the packaged hint rules. Hints from one rule with the
    same operator and parameters are merged and list every matched place.
    Raises OperatorError if question is not a string, and HintRuleError if
    the packaged rules are not valid.
    """
    if not isinstance(question, str):
        raise OperatorError(f"question must be a string, got {question!r}")
    if rules is None:
        rules = load_hint_rules()
    matches = _drop_contained(_find_matches(question, rules))
    return _merge_hints(sorted(matches, key=lambda match: match.words.start))


def _find_matches(question: str, rules: Sequence[HintRule]) -> list[_Match]:
    """Return every match of every phrase, once per rule and place."""
    found: dict[tuple[str, int, int], _Match] = {}
    for rule in rules:
        for pattern in rule.patterns:
            for match in pattern.finditer(question):
                words = MatchedWords(match.group(0), match.start(), match.end())
                key = (rule.name, words.start, words.end)
                found.setdefault(key, _Match(rule, words, match.groupdict()))
    return list(found.values())


def _drop_contained(matches: list[_Match]) -> list[_Match]:
    """Return the matches that do not lie strictly inside a longer match."""
    return [
        match
        for match in matches
        if not any(_is_strictly_inside(match.words, other.words) for other in matches)
    ]


def _is_strictly_inside(inner: MatchedWords, outer: MatchedWords) -> bool:
    """Return True if inner is within outer and shorter than it."""
    inside = outer.start <= inner.start and inner.end <= outer.end
    return inside and (inner.end - inner.start) < (outer.end - outer.start)


def _merge_hints(matches: list[_Match]) -> list[Hint]:
    """Return one hint per rule, operator and parameters, with all its words."""
    merged: dict[tuple[object, ...], Hint] = {}
    for match in matches:
        for template in match.rule.hints:
            parameters = _fill_parameters(template.parameters, match.values)
            key = (match.rule.name, template.operator, *sorted(parameters.items()))
            earlier = merged.get(key)
            words = (earlier.words if earlier else ()) + (match.words,)
            merged[key] = Hint(
                template.operator, MappingProxyType(parameters), words, match.rule.name
            )
    return list(merged.values())


def _fill_parameters(
    parameters: Mapping[str, object], values: Mapping[str, str]
) -> dict[str, object]:
    """Return the parameters with "{n}" and "{word}" replaced by matched text."""
    filled: dict[str, object] = {}
    for key, value in parameters.items():
        placeholder = PLACEHOLDER.fullmatch(value) if isinstance(value, str) else None
        filled[key] = (
            _placeholder_value(placeholder.group(1), values[placeholder.group(1)])
            if placeholder
            else value
        )
    return filled


def _placeholder_value(name: str, text: str) -> object:
    """Return a matched number as an int and a matched word in lower case."""
    if name == "n":
        return int(text) if text.isdigit() else NUMBER_WORDS[text.lower()]
    return text.lower()
