"""Tests for the pipeline's day-gap readings of the window stage (ANT-122)."""

from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.answer import covers_hints, covers_values
from brutal_sql.runtime.operators.test_window import ORDERS, shop_graph
from brutal_sql.runtime.operators.window_day_gap import DAY_GAP
from brutal_sql.runtime.pipeline import expand_candidates
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.runtime.pipeline_steps import window_stage_readings
from brutal_sql.scoring.retrieve import Match

GRAPH = shop_graph()
AFTER_THE = "orders placed more than 30 days after the previous order"


def readings_of(question: str) -> list:
    """Return the window stage's readings of the question's window hint."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    return window_stage_readings(hint, question, extract_values(question, GRAPH))


def expand(question: str) -> list[Version]:
    """Return the pipeline's versions of ORDERS for the question."""
    hints = read_hints(question)
    values = extract_values(question, GRAPH, hints)
    return expand_candidates(
        question, [Match(ORDERS, 0.5, 1)], hints, values, graph=GRAPH
    )


def test_a_number_in_the_form_is_a_day_gap_reading_not_a_plain_value() -> None:
    plain, gap = readings_of(AFTER_THE)
    assert plain.parameter_sets == (
        {"hint": plain.parameter_sets[0]["hint"], "question": AFTER_THE},
    )
    (parameters,) = gap.parameter_sets
    assert "value" not in parameters
    assert parameters[DAY_GAP].value == 30


def test_the_day_gap_reading_uses_the_comparison_number_and_after_words() -> None:
    _, gap = readings_of(AFTER_THE)
    texts = [words.text for words in gap.words]
    assert texts == ["more than", "30", "days after the", "previous"]
    assert [words.start for words in gap.words] == sorted(w.start for w in gap.words)


def test_a_number_outside_the_form_keeps_its_plain_value_reading() -> None:
    question = "orders more than 30 days since previous order per customer"
    readings = readings_of(question)
    assert len(readings) == 2
    assert "value" in readings[1].parameter_sets[0]
    assert DAY_GAP not in readings[1].parameter_sets[0]


def test_no_number_gives_only_the_plain_reading() -> None:
    assert len(readings_of("orders with time since the previous order")) == 1


def test_the_filtered_version_covers_every_hint_and_number() -> None:
    hints = read_hints(AFTER_THE)
    values = extract_values(AFTER_THE, GRAPH, hints)
    versions = expand(AFTER_THE)
    filtered = [v for v in versions if v.bound_values]
    (version,) = filtered
    assert version.operators == ("window",)
    assert dict(version.bound_values) == {"value1": 30}
    assert covers_hints(version, hints) and covers_values(version, values)
    unfiltered = [v for v in versions if not v.bound_values]
    assert not any(covers_values(v, values) for v in unfiltered)


def test_a_phrase_that_is_not_the_form_gets_no_filtered_version() -> None:
    for question in (
        "orders placed more than 30 days after their previous order",
        "orders placed no more than 30 days after the previous order",
        "orders placed more than 0 days after the previous order",
    ):
        assert not any(v.bound_values for v in expand(question))
