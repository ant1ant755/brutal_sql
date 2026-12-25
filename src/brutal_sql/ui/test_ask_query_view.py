"""Unit tests for the parts of the Ask answer: values, trail, versions, hints."""

from brutal_sql.runtime.answer import ScoredVersion
from brutal_sql.runtime.answer_hints import ClosestMatch
from brutal_sql.runtime.answer_trail import ScoredSentence, Trail, TrailStep
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.scoring import Match
from brutal_sql.ui import ask_query_view
from brutal_sql.ui.test_ask_page import PLAIN

TOP_N = Trail(
    (ScoredSentence("customer placed orders.", 0.574),),
    (TrailStep("top_n_per_group", ("latest 2", "per customer")),),
    ScoredSentence("customer placed orders, latest 2 per customer.", 0.836),
)


def scored(score: float) -> ScoredVersion:
    """A plain version of PLAIN with score."""
    return ScoredVersion(Version(PLAIN, (Match(PLAIN, score, 1),)), score)


def test_bound_values_are_listed_by_placeholder() -> None:
    rows = ask_query_view.bound_value_rows({"value1": 2, "name": "O'Neil"})
    assert rows == [
        {"Placeholder": "%(value1)s", "Value": "2"},
        {"Placeholder": "%(name)s", "Value": '"O\'Neil"'},
    ]


def test_no_bound_values_give_no_rows() -> None:
    assert ask_query_view.bound_value_rows({}) == []


def test_trail_steps_are_base_operator_and_final() -> None:
    assert ask_query_view.trail_steps(TOP_N) == [
        "1. base: customer placed orders. (0.574)",
        '2. operator: top_n_per_group from "latest 2", "per customer"',
        "3. final: customer placed orders, latest 2 per customer. (0.836)",
    ]


def test_a_trail_with_no_operator_has_two_steps() -> None:
    plain = Trail((ScoredSentence("orders.", 0.5),), (), ScoredSentence("orders.", 0.6))
    assert len(ask_query_view.trail_steps(plain)) == 2


def test_version_rows_skip_the_chosen_and_stop_at_count() -> None:
    versions = [scored(0.9), scored(0.8), scored(0.7), scored(0.6)]
    rows = ask_query_view.version_rows(versions, count=2)
    assert [row["Rank"] for row in rows] == [2, 3]
    assert rows[0]["Score"] == "0.800" and rows[0]["Operators"] == "none"
    assert rows[0]["Sentence"] == PLAIN.sentence


def test_version_rows_of_one_or_no_version_are_empty() -> None:
    assert ask_query_view.version_rows([scored(0.9)]) == []
    assert ask_query_view.version_rows([]) == []


def test_hint_lines_number_each_hint_and_indent_its_trail() -> None:
    hint = ClosestMatch("customer placed orders.", 0.41, TOP_N)
    lines = ask_query_view.hint_lines([hint])
    assert lines[0] == "1. customer placed orders. (score 0.410)"
    assert len(lines) == 4 and all(line.startswith("     ") for line in lines[1:])


def test_no_hints_give_no_lines() -> None:
    assert ask_query_view.hint_lines([]) == []
