"""Hint rules: which words in a question ask for which operator (M5.02).

The rules live in hint_rules.json next to this module, so they can be tuned
without code changes. The file holds {"rules": [...]}, and each rule has:

* name: a unique name, reported with every hint the rule gives.
* phrases: the words that trigger the rule, matched as whole words and
  ignoring case. "{n}" stands for a number from 1 (digits, or the words one
  to ten) and "{word}" for one word that is not a stopword such as "the" or
  "of", e.g. "top {n}" or "per {word}".
* hints: what the rule asks for. Each hint is either
  - an operator hint, {"operator": name, "parameters": {...}}. A rule with
    several operator hints is ambiguous: each is one reading, and the
    pipeline makes one version for each; or
  - a modifier, {"adds_to": [operator, ...], "parameters": {...}}: its
    parameters are added to the hints of those operators found in the same
    question, e.g. "per customer" adds partition = "customer" to a top-N
    per group or window hint. A modifier is not an operator of its own.
  A parameter value "{n}" or "{word}" takes the matched number or word.

The file is checked when it is loaded: an unknown operator, a bad phrase or
a placeholder a phrase does not have raises HintRuleError.

Known noise, left to the operators' applies_to and to re-scoring: a bare
"or" gives a UNION hint ("one or more"), and "first" gives MIN / ascending
order even in "first name".
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from importlib import resources
from pathlib import Path
from types import MappingProxyType

from brutal_sql.runtime.operator import OperatorError

RULES_FILE = "hint_rules.json"
HINT_OPERATORS = frozenset(
    {
        "agg_fill",
        "compare_group",
        "compare_overall",
        "order_limit",
        "ratio",
        "top_n_per_group",
        "union",
        "where",
        "window",
    }
)
"""The operators a hint can name: the operators M5.05 to M5.13 register.

A filter on an aggregate is the where operator too (it writes HAVING), and
PARTITION BY is a parameter of top_n_per_group, window and compare_group.
"""
STOPWORDS = frozenset(
    "a an the of this that these those its their his her my our your".split()
)
NUMBER_WORDS: Mapping[str, int] = MappingProxyType(
    {
        word: number
        for number, word in enumerate(
            "one two three four five six seven eight nine ten".split(), start=1
        )
    }
)
PLACEHOLDER_PATTERNS: Mapping[str, str] = MappingProxyType(
    {
        "n": r"[1-9][0-9]*|" + "|".join(NUMBER_WORDS),
        "word": r"(?!(?:" + "|".join(sorted(STOPWORDS)) + r")\b)[^\W\d_]\w*",
    }
)
PLACEHOLDER = re.compile(r"\{(\w*)\}")
PHRASE_WORD = re.compile(r"\w+")
RULE_KEYS = frozenset({"name", "phrases", "hints"})
OPERATOR_HINT_KEYS = frozenset({"operator", "parameters"})
MODIFIER_KEYS = frozenset({"adds_to", "parameters"})


class HintRuleError(OperatorError):
    """Raised when the hint rules are not valid."""


@dataclass(frozen=True)
class HintTemplate:
    """One hint of a rule, with its parameters (maybe placeholders).

    An operator hint names its operator and has an empty adds_to. A modifier
    has operator "" and lists in adds_to the operators it adds parameters to.
    """

    operator: str
    parameters: Mapping[str, object]
    adds_to: frozenset[str] = frozenset()


@dataclass(frozen=True)
class HintRule:
    """One rule: its name, a compiled pattern per phrase, and its hints."""

    name: str
    patterns: tuple[re.Pattern[str], ...]
    hints: tuple[HintTemplate, ...]


def load_hint_rules(path: Path | None = None) -> tuple[HintRule, ...]:
    """Return the hint rules read from path, or from the packaged rule file.

    Raises HintRuleError if the file cannot be read, is not JSON, or holds a
    rule that is not valid (e.g. it names an unknown operator).
    """
    if path is None:
        return _packaged_rules()
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise HintRuleError(f"cannot read hint rules from {path}: {error}") from error
    return parse_hint_rules(text, source=str(path))


@cache
def _packaged_rules() -> tuple[HintRule, ...]:
    """Return the rules of the hint_rules.json shipped with this package."""
    text = resources.files(__package__).joinpath(RULES_FILE).read_text("utf-8")
    return parse_hint_rules(text, source=RULES_FILE)


def parse_hint_rules(text: str, source: str = "<text>") -> tuple[HintRule, ...]:
    """Return the hint rules in a JSON text; raise HintRuleError if invalid."""
    try:
        data = json.loads(text)
    except ValueError as error:
        raise HintRuleError(f"{source} is not valid JSON: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise HintRuleError(f'{source} must hold {{"rules": [...]}}')
    rules = tuple(_parse_rule(entry, source) for entry in data["rules"])
    names = [rule.name for rule in rules]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise HintRuleError(f"{source}: rule names used twice: {duplicates!r}")
    return rules


def _parse_rule(entry: object, source: str) -> HintRule:
    """Return one checked rule; raise HintRuleError naming what is wrong."""
    if not isinstance(entry, dict) or set(entry) != RULE_KEYS:
        raise HintRuleError(
            f"{source}: each rule needs exactly {sorted(RULE_KEYS)!r}, got {entry!r}"
        )
    name, phrases, hints = entry["name"], entry["phrases"], entry["hints"]
    if not isinstance(name, str) or not name.strip():
        raise HintRuleError(f"{source}: rule name must be a non-empty string")
    for key, value in (("phrases", phrases), ("hints", hints)):
        if not isinstance(value, list) or not value:
            raise HintRuleError(f"{source}: rule {name!r} needs a non-empty {key}")
    shared = set.intersection(*(_placeholders(phrase, name) for phrase in phrases))
    return HintRule(
        name=name,
        patterns=tuple(compile_phrase(phrase) for phrase in phrases),
        hints=tuple(_parse_hint(hint, name, shared) for hint in hints),
    )


def _placeholders(phrase: object, rule: str) -> set[str]:
    """Return the placeholders of a phrase; raise HintRuleError if it is bad."""
    if not isinstance(phrase, str) or not PHRASE_WORD.search(
        PLACEHOLDER.sub("", phrase)
    ):
        raise HintRuleError(f"rule {rule!r}: phrase must have words, got {phrase!r}")
    names = PLACEHOLDER.findall(phrase)
    unknown = sorted(set(names) - set(PLACEHOLDER_PATTERNS))
    if unknown or len(names) != len(set(names)):
        raise HintRuleError(
            f"rule {rule!r}: phrase {phrase!r} may use each of "
            f"{sorted(PLACEHOLDER_PATTERNS)!r} once; got {names!r}"
        )
    for token in phrase.split():
        if not PLACEHOLDER.fullmatch(token) and not re.fullmatch(r"\w+", token):
            raise HintRuleError(
                f"rule {rule!r}: phrase {phrase!r} may hold only words and "
                f"placeholders, got {token!r}"
            )
    return set(names)


def compile_phrase(phrase: str) -> re.Pattern[str]:
    """Return a whole-word, case-insensitive pattern for a checked phrase.

    Words may be split by any whitespace; "{n}" and "{word}" become named
    groups, e.g. "top {n}" matches "Top 3" and "top three". Raises
    HintRuleError if the phrase has no words, an unknown placeholder or a
    token that is neither a word nor a placeholder.
    """
    _placeholders(phrase, "<phrase>")
    parts = []
    for token in phrase.split():
        placeholder = PLACEHOLDER.fullmatch(token)
        if placeholder:
            name = placeholder.group(1)
            parts.append(f"(?P<{name}>{PLACEHOLDER_PATTERNS[name]})")
        else:
            parts.append(re.escape(token))
    return re.compile(r"\b" + r"\s+".join(parts) + r"\b", re.IGNORECASE)


def _parse_hint(entry: object, rule: str, placeholders: set[str]) -> HintTemplate:
    """Return one checked hint or modifier; raise HintRuleError if it is bad."""
    if not isinstance(entry, dict) or set(entry) not in (
        OPERATOR_HINT_KEYS,
        MODIFIER_KEYS,
    ):
        raise HintRuleError(
            f"rule {rule!r}: each hint needs exactly {sorted(OPERATOR_HINT_KEYS)!r}"
            f" or {sorted(MODIFIER_KEYS)!r}"
        )
    parameters = entry["parameters"]
    if not isinstance(parameters, dict):
        raise HintRuleError(f"rule {rule!r}: parameters must be an object")
    for value in parameters.values():
        _check_parameter(value, rule, placeholders)
    frozen = MappingProxyType(dict(parameters))
    if "adds_to" in entry:
        return HintTemplate("", frozen, _parse_targets(entry["adds_to"], rule))
    return HintTemplate(_known_operator(entry["operator"], rule), frozen)


def _parse_targets(targets: object, rule: str) -> frozenset[str]:
    """Return a modifier's operators; raise HintRuleError unless all known."""
    if not isinstance(targets, list) or not targets:
        raise HintRuleError(f"rule {rule!r}: adds_to must be a non-empty list")
    return frozenset(_known_operator(target, rule) for target in targets)


def _known_operator(operator: object, rule: str) -> str:
    """Return operator if it is a known hint operator; else raise HintRuleError."""
    if not isinstance(operator, str) or operator not in HINT_OPERATORS:
        raise HintRuleError(
            f"rule {rule!r}: unknown operator {operator!r}; "
            f"known: {sorted(HINT_OPERATORS)!r}"
        )
    return operator


def _check_parameter(value: object, rule: str, placeholders: set[str]) -> None:
    """Raise HintRuleError unless value is a scalar every phrase can fill."""
    if not isinstance(value, (str, bool, int, float)):
        raise HintRuleError(
            f"rule {rule!r}: parameter values must be strings, numbers or "
            f"booleans, got {value!r}"
        )
    placeholder = PLACEHOLDER.fullmatch(value) if isinstance(value, str) else None
    if placeholder and placeholder.group(1) not in placeholders:
        raise HintRuleError(
            f"rule {rule!r}: parameter {value!r} needs that placeholder in "
            "every phrase of the rule"
        )
