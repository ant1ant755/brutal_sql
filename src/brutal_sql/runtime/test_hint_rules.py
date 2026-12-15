"""Tests for loading and checking the hint rules (ANT-93)."""

import json
from pathlib import Path

import pytest

from brutal_sql.runtime import (
    HINT_OPERATORS,
    HintRuleError,
    OperatorError,
    compile_phrase,
    load_hint_rules,
    parse_hint_rules,
    require_operator_name,
)


def rule(**changes: object) -> dict[str, object]:
    """Return a valid rule with the given keys changed."""
    valid: dict[str, object] = {
        "name": "top_n",
        "phrases": ["top {n}"],
        "hints": [{"operator": "limit", "parameters": {"n": "{n}"}}],
    }
    return {**valid, **changes}


def rules_text(*rules: object) -> str:
    """Return a rule file text holding the given rules."""
    return json.dumps({"rules": list(rules)})


def test_packaged_rules_load_and_name_known_operators() -> None:
    rules = load_hint_rules()
    assert len(rules) >= 11
    assert {hint.operator for each in rules for hint in each.hints} <= HINT_OPERATORS
    assert load_hint_rules() is rules


def test_rules_load_from_a_given_file(tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    path.write_text(rules_text(rule()), encoding="utf-8")
    (loaded,) = load_hint_rules(path)
    assert loaded.name == "top_n"
    assert loaded.hints[0].operator == "limit"
    assert dict(loaded.hints[0].parameters) == {"n": "{n}"}


def test_hint_operators_are_valid_operator_names() -> None:
    for name in HINT_OPERATORS:
        require_operator_name(name)


def test_unknown_operator_raises_at_load(tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    bad_hint = {"operator": "teleport", "parameters": {}}
    path.write_text(rules_text(rule(hints=[bad_hint])), encoding="utf-8")
    with pytest.raises(HintRuleError, match="unknown operator 'teleport'"):
        load_hint_rules(path)


def test_hint_rule_error_is_an_operator_error() -> None:
    assert issubclass(HintRuleError, OperatorError)


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(HintRuleError, match="cannot read hint rules"):
        load_hint_rules(tmp_path / "missing.json")


@pytest.mark.parametrize("text", ["not json", "[]", '{"rules": {}}', "{}"])
def test_file_that_is_not_a_rule_list_raises(text: str) -> None:
    with pytest.raises(HintRuleError):
        parse_hint_rules(text)


BAD_RULES = [
    ("not a rule", "each rule needs exactly"),
    ({"name": "x", "phrases": ["a"]}, "each rule needs exactly"),
    ({**rule(), "extra": 1}, "each rule needs exactly"),
    (rule(name=""), "rule name must be"),
    (rule(name=3), "rule name must be"),
    (rule(phrases=[]), "non-empty phrases"),
    (rule(phrases="top {n}"), "non-empty phrases"),
    (rule(hints=[]), "non-empty hints"),
    (rule(phrases=["top {n}", "   "]), "phrase must have words"),
    (rule(phrases=["{n}"]), "phrase must have words"),
    (rule(phrases=[7]), "phrase must have words"),
    (rule(phrases=["top {count}"]), "may use each of"),
    (rule(phrases=["{n} to {n}"]), "may use each of"),
    (rule(phrases=["top-{n}"]), "only words and placeholders"),
    (rule(phrases=["top {n}", "best"]), "needs that placeholder"),
    (rule(hints=[{"operator": "limit"}]), "each hint needs exactly"),
    (rule(hints=[{"operator": "limit", "parameters": []}]), "must be an object"),
    (rule(hints=[{"operator": "limit", "parameters": {"n": [3]}}]), "values must"),
    (rule(hints=[{"operator": "limit", "parameters": {"n": None}}]), "values must"),
    (rule(hints=[{"operator": 5, "parameters": {}}]), "unknown operator"),
]


@pytest.mark.parametrize(("bad_rule", "message"), BAD_RULES)
def test_invalid_rule_raises_at_load(bad_rule: object, message: str) -> None:
    with pytest.raises(HintRuleError, match=message):
        parse_hint_rules(rules_text(bad_rule))


def test_rule_names_must_be_unique() -> None:
    with pytest.raises(HintRuleError, match="used twice"):
        parse_hint_rules(rules_text(rule(), rule()))


def test_fixed_parameter_values_are_kept() -> None:
    hint = {"operator": "where", "parameters": {"comparison": ">", "strict": True}}
    (parsed,) = parse_hint_rules(rules_text(rule(hints=[hint])))
    assert dict(parsed.hints[0].parameters) == {"comparison": ">", "strict": True}


def test_compiled_phrase_matches_whole_words_and_number_words() -> None:
    pattern = compile_phrase("top {n}")
    match = pattern.search("Show the TOP three")
    assert match is not None and match.group("n") == "three"
    assert pattern.search("top 12 rows").group("n") == "12"  # type: ignore[union-attr]


def test_compiled_phrase_does_not_match_parts_of_words() -> None:
    pattern = compile_phrase("top {n}")
    assert pattern.search("topper 3") is None
    assert pattern.search("top eleven") is None
    assert compile_phrase("per {word}").search("percentage of sales") is None
