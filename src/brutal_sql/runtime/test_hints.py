"""Tests for reading hints from a question (ANT-93)."""

import pytest

from brutal_sql.runtime import (
    Hint,
    HintRule,
    MatchedWords,
    OperatorError,
    parse_hint_rules,
    read_hints,
)

SUM = ("agg_fill", {"function": "SUM"})
AVG = ("agg_fill", {"function": "AVG"})
MAX = ("agg_fill", {"function": "MAX"})
DESC = ("order_limit", {"direction": "DESC"})
MIN = ("agg_fill", {"function": "MIN"})
ASC = ("order_limit", {"direction": "ASC"})
ONE_DESC = ("order_limit", {"direction": "DESC", "n": 1})
ONE_ASC = ("order_limit", {"direction": "ASC", "n": 1})


def found(question: str) -> list[tuple[str, dict[str, object]]]:
    """Return each hint of the question as (operator, parameters)."""
    return [(hint.operator, dict(hint.parameters)) for hint in read_hints(question)]


def rules_found(question: str) -> set[str]:
    """Return the names of the rules that matched the question.

    A hint with a modifier names both rules, e.g. "top_n+each".
    """
    return {name for hint in read_hints(question) for name in hint.rule.split("+")}


def first_n(direction: str, n: int) -> list[tuple[str, dict[str, object]]]:
    """Return the overall and the per-group readings of "the first n"."""
    return [
        ("order_limit", {"direction": direction, "n": n}),
        ("top_n_per_group", {"direction": direction, "n": n}),
    ]


def where(comparison: str) -> list[tuple[str, dict[str, object]]]:
    """Return the WHERE hint of a comparison (HAVING is the same operator)."""
    return [("where", {"comparison": comparison})]


def compare(comparison: str) -> list[tuple[str, dict[str, object]]]:
    """Return the overall and the per-group readings of "above average"."""
    parameters = {"comparison": comparison, "function": "AVG"}
    return [("compare_overall", parameters), ("compare_group", parameters)]


# One rule row of the ticket per block: each phrase in a question, and the
# hints it must give.
POSITIVE = [
    *[(f"What is the {word} amount?", [SUM]) for word in ("total", "sum", "overall")],
    ("How much was spent", [SUM]),
    *[(f"the {word} price", [AVG]) for word in ("average", "mean", "typical")],
    *[
        (f"Show {word} orders", [MAX, DESC])
        for word in ("highest", "largest", "maximum", "latest", "most recent")
    ],
    *[
        (f"Show {word} orders", [MIN, ASC])
        for word in ("lowest", "smallest", "minimum", "earliest", "first")
    ],
    *[
        (f"customer with {words} orders", [MAX, ONE_DESC])
        for words in ("the most", "the highest", "the largest")
    ],
    *[
        (f"customer with {words} orders", [MIN, ONE_ASC])
        for words in ("the least", "the fewest", "the lowest", "the smallest")
    ],
    ("top 5 orders", first_n("DESC", 5)),
    ("the 4 most loyal", first_n("DESC", 4)),
    ("latest 2 orders", first_n("DESC", 2)),
    ("the 2 latest orders", first_n("DESC", 2)),
    ("most recent three orders", first_n("DESC", 3)),
    ("the 3 most recent orders", first_n("DESC", 3)),
    ("the last 7 orders", first_n("DESC", 7)),
    ("earliest 2 orders", first_n("ASC", 2)),
    ("the 2 earliest orders", first_n("ASC", 2)),
    ("first ten rows", first_n("ASC", 10)),
    ("orders more than 5", where(">")),
    ("price greater than 5", where(">")),
    ("orders after 2020", where(">")),
    ("at least 5 orders", where(">=")),
    ("price greater than or equal to 5", where(">=")),
    ("price more than or equal to 5", where(">=")),
    ("less than 5 orders", where("<")),
    ("fewer than 5 orders", where("<")),
    ("orders before 2020", where("<")),
    ("at most 5 orders", where("<=")),
    ("price less than or equal to 5", where("<=")),
    ("fewer than or equal to 5 orders", where("<=")),
    ("between 2 and 3", where("BETWEEN")),
    ("price equal to 5", where("=")),
    ("price above average", compare(">")),
    ("price above the average", compare(">")),
    ("price below average", compare("<")),
    ("price below the average", compare("<")),
    *[
        (f"the {word} of returns", [("ratio", {"percent": True})])
        for word in ("percentage", "percent")
    ],
    *[
        (f"the {word} of returns", [("ratio", {"percent": False})])
        for word in ("ratio", "share", "proportion", "fraction")
    ],
    ("the previous order", [("window", {"kind": "previous"})]),
    ("days since last order", [("window", {"kind": "previous"})]),
    ("the running total of sales", [("window", {"kind": "running_total"})]),
    ("cumulative sales", [("window", {"kind": "running_total"})]),
    ("customers in Paris or Rome", [("union", {})]),
]

# One question per rule row that must not trigger it (whole words only).
NEGATIVE = [
    ("Show a summary of totals", "sum"),
    ("Which meaningful averaged values", "average"),
    ("The highly maximal mostly recently", "highest"),
    ("Firstly the lowly minimal", "lowest"),
    ("Show most orders", "the_most"),
    ("At least one order", "the_least"),
    ("The top products", "top_n"),
    ("The latest orders", "latest_n"),
    ("The earliest orders", "earliest_n"),
    ("A superb eachother", "each"),
    ("More orders than at leastways", "more_than"),
    ("A last stand at leastways", "at_least"),
    ("Less of the morning before", "at_most"),
    ("The betweenness centrality", "between"),
    ("Lesser thanks beforehand", "less_than"),
    ("The equality of tools", "equal_to"),
    ("Price is above the mean", "above_average"),
    ("Price is below the mean", "below_average"),
    ("The percentile of sales", "percentage"),
    ("The shared rational proportions", "ratio"),
    ("The previously lasting sinceless", "previous"),
    ("A running count in total", "running_total"),
    ("Orders and ordinal origins", "union"),
]


@pytest.mark.parametrize(("question", "expected"), POSITIVE)
def test_each_rule_phrase_gives_its_hints(
    question: str, expected: list[tuple[str, dict[str, object]]]
) -> None:
    assert found(question) == expected


@pytest.mark.parametrize(("question", "rule"), NEGATIVE)
def test_each_rule_does_not_match_other_words(question: str, rule: str) -> None:
    assert rule not in rules_found(question)


def test_question_without_hint_words_gives_no_hints() -> None:
    assert read_hints("List the customers") == []
    assert read_hints("") == []


def test_top_3_products_by_total_sales_per_category() -> None:
    assert found("Top 3 products by total sales per category") == [
        ("order_limit", {"direction": "DESC", "n": 3}),
        ("top_n_per_group", {"direction": "DESC", "n": 3, "partition": "category"}),
        SUM,
    ]


def test_each_hint_reports_its_matched_words_and_positions() -> None:
    question = "Top 3 products by total sales per category"
    hints = read_hints(question)
    assert [hint.matched_text for hint in hints] == [
        ("Top 3",),
        ("Top 3", "per category"),
        ("total",),
    ]
    for hint in hints:
        for words in hint.words:
            assert question[words.start : words.end] == words.text
    assert hints[2].words == (MatchedWords("total", 18, 23),)
    assert hints[2].rule == "sum"
    assert hints[1].rule == "top_n+each"


def test_matching_ignores_case_and_extra_spaces() -> None:
    assert found("MOST   RECENT orders") == [MAX, DESC]


def test_number_words_one_to_ten_count_as_numbers() -> None:
    for number, word in enumerate(
        "one two three four five six seven eight nine ten".split(), start=1
    ):
        assert found(f"top {word} orders")[0] == (
            "order_limit",
            {"direction": "DESC", "n": number},
        )


def test_number_words_above_ten_are_not_numbers() -> None:
    assert "top_n" not in rules_found("top eleven orders")


@pytest.mark.parametrize("question", ["top 0 orders", "latest 0 orders", "top -2"])
def test_a_number_below_one_is_not_a_count(question: str) -> None:
    assert {"top_n", "latest_n"}.isdisjoint(rules_found(question))


def test_match_inside_a_longer_match_is_dropped() -> None:
    assert found("the running total") == [("window", {"kind": "running_total"})]
    assert found("first 3 orders") == first_n("ASC", 3)
    assert found("latest 5 orders") == first_n("DESC", 5)


def test_or_equal_to_gives_one_comparison_and_no_union() -> None:
    assert found("price greater than or equal to 5") == where(">=")
    assert found("price less than or equal to 5") == where("<=")
    assert found("price greater than 5 or equal to 9") == [
        *where(">"),
        ("union", {}),
        *where("="),
    ]


def test_partly_overlapping_matches_are_all_kept() -> None:
    assert found("the most recent order") == [MAX, ONE_DESC, DESC]


def test_the_most_gives_max_and_order_limit_one() -> None:
    assert found("the customer with the most orders") == [MAX, ONE_DESC]
    assert found("which customer spent the most") == [SUM, MAX, ONE_DESC]


def test_repeated_words_merge_into_one_hint_with_every_place() -> None:
    hints = read_hints("total sales and total cost")
    assert len(hints) == 1
    assert hints[0].words == (
        MatchedWords("total", 0, 5),
        MatchedWords("total", 16, 21),
    )


def test_hint_parameters_are_read_only() -> None:
    hint = read_hints("top 3 orders")[0]
    assert isinstance(hint, Hint)
    with pytest.raises(TypeError):
        hint.parameters["n"] = 4  # type: ignore[index]


def test_read_hints_uses_the_given_rules() -> None:
    rules = parse_hint_rules(
        '{"rules": [{"name": "rank", "phrases": ["rank"],'
        ' "hints": [{"operator": "order_limit",'
        ' "parameters": {"direction": "DESC"}}]}]}'
    )
    assert found_with(rules, "rank the total sales") == [DESC]
    assert read_hints("rank the total sales", rules=()) == []


def found_with(
    rules: tuple[HintRule, ...], question: str
) -> list[tuple[str, dict[str, object]]]:
    """Return each hint the given rules find, as (operator, parameters)."""
    return [
        (hint.operator, dict(hint.parameters))
        for hint in read_hints(question, rules=rules)
    ]


@pytest.mark.parametrize("question", [None, 3, b"top 3"])
def test_question_that_is_not_a_string_is_rejected(question: object) -> None:
    with pytest.raises(OperatorError, match="question must be a string"):
        read_hints(question)  # type: ignore[arg-type]
