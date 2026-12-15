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
DESC = ("order_by", {"direction": "DESC"})
MIN = ("agg_fill", {"function": "MIN"})
ASC = ("order_by", {"direction": "ASC"})


def found(question: str) -> list[tuple[str, dict[str, object]]]:
    """Return each hint of the question as (operator, parameters)."""
    return [(hint.operator, dict(hint.parameters)) for hint in read_hints(question)]


def rules_found(question: str) -> set[str]:
    """Return the names of the rules that matched the question."""
    return {hint.rule for hint in read_hints(question)}


def where_and_having(comparison: str) -> list[tuple[str, dict[str, object]]]:
    """Return the WHERE and HAVING readings of a comparison."""
    return [
        ("where", {"comparison": comparison}),
        ("having", {"comparison": comparison}),
    ]


# One rule row of the ticket per block: each phrase in a question, and the
# hints it must give.
POSITIVE = [
    *[(f"What is the {word} amount?", [SUM]) for word in ("total", "sum", "overall")],
    ("How much was spent", [SUM]),
    *[(f"the {word} price", [AVG]) for word in ("average", "mean", "typical")],
    *[
        (f"The {word} order", [MAX, DESC])
        for word in ("highest", "largest", "maximum", "latest", "most recent")
    ],
    *[
        (f"The {word} order", [MIN, ASC])
        for word in ("lowest", "smallest", "minimum", "earliest", "first")
    ],
    ("top 5 orders", [("limit", {"n": 5}), ("top_n_per_group", {"n": 5})]),
    ("the 4 most loyal", [("limit", {"n": 4}), ("top_n_per_group", {"n": 4})]),
    ("first ten rows", [("limit", {"n": 10}), ("top_n_per_group", {"n": 10})]),
    ("orders of each customer", [("partition_by", {"group": "customer"})]),
    ("sales per region", [("partition_by", {"group": "region"})]),
    ("orders for every Store", [("partition_by", {"group": "store"})]),
    ("orders more than 5", where_and_having(">")),
    ("price greater than 5", where_and_having(">")),
    ("orders after 2020", where_and_having(">")),
    ("at least 5 orders", where_and_having(">=")),
    ("less than 5 orders", where_and_having("<")),
    ("fewer than 5 orders", where_and_having("<")),
    ("orders before 2020", where_and_having("<")),
    ("at most 5 orders", where_and_having("<=")),
    ("between 2 and 3", where_and_having("BETWEEN")),
    ("price equal to 5", where_and_having("=")),
    (
        "price above average",
        [("compare_aggregate", {"function": "AVG", "direction": "above"})],
    ),
    (
        "price below average",
        [("compare_aggregate", {"function": "AVG", "direction": "below"})],
    ),
    *[
        (f"the {word} of returns", [("ratio", {})])
        for word in ("percentage", "ratio", "share", "proportion")
    ],
    ("the previous order", [("window", {"function": "LAG"})]),
    ("days since last order", [("window", {"function": "LAG"})]),
    ("the running total of sales", [("window", {"function": "SUM"})]),
    ("cumulative sales", [("window", {"function": "SUM"})]),
    ("customers in Paris or Rome", [("union", {})]),
]

# One question per rule row that must not trigger it (whole words only).
NEGATIVE = [
    ("Show a summary of totals", "sum"),
    ("Which meaningful averaged values", "average"),
    ("The highly maximal mostly recently", "highest"),
    ("Firstly the lowly minimal", "lowest"),
    ("The top products", "top_n"),
    ("A superb eachother", "each"),
    ("More orders than at leastways", "more_than"),
    ("A last stand at leastways", "at_least"),
    ("Less of the morning before", "at_most"),
    ("The betweenness centrality", "between"),
    ("Lesser thanks beforehand", "less_than"),
    ("The equality of tools", "equal_to"),
    ("Price is above the average", "above_average"),
    ("Price is below the mean", "below_average"),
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
        ("limit", {"n": 3}),
        ("top_n_per_group", {"n": 3}),
        SUM,
        ("partition_by", {"group": "category"}),
    ]


def test_each_hint_reports_its_matched_words_and_positions() -> None:
    question = "Top 3 products by total sales per category"
    hints = read_hints(question)
    assert [hint.matched_text for hint in hints] == [
        ("Top 3",),
        ("Top 3",),
        ("total",),
        ("per category",),
    ]
    for hint in hints:
        for words in hint.words:
            assert question[words.start : words.end] == words.text
    assert hints[2].words == (MatchedWords("total", 18, 23),)
    assert hints[2].rule == "sum"


def test_matching_ignores_case_and_extra_spaces() -> None:
    assert found("MOST   RECENT orders") == [MAX, DESC]


def test_number_words_one_to_ten_count_as_numbers() -> None:
    for number, word in enumerate(
        "one two three four five six seven eight nine ten".split(), start=1
    ):
        assert found(f"top {word} orders")[0] == ("limit", {"n": number})


def test_number_words_above_ten_are_not_numbers() -> None:
    assert "top_n" not in rules_found("top eleven orders")


def test_match_inside_a_longer_match_is_dropped() -> None:
    assert found("the running total") == [("window", {"function": "SUM"})]
    assert found("first 3 orders") == [
        ("limit", {"n": 3}),
        ("top_n_per_group", {"n": 3}),
    ]


def test_partly_overlapping_matches_are_all_kept() -> None:
    assert found("the 3 most recent orders") == [
        ("limit", {"n": 3}),
        ("top_n_per_group", {"n": 3}),
        MAX,
        DESC,
    ]


def test_repeated_words_merge_into_one_hint_with_every_place() -> None:
    hints = read_hints("total sales and total cost")
    assert len(hints) == 1
    assert hints[0].words == (
        MatchedWords("total", 0, 5),
        MatchedWords("total", 16, 21),
    )


def test_different_parameters_give_separate_hints() -> None:
    assert found("sales per region for each store") == [
        ("partition_by", {"group": "region"}),
        ("partition_by", {"group": "store"}),
    ]


def test_hint_parameters_are_read_only() -> None:
    hint = read_hints("top 3 orders")[0]
    assert isinstance(hint, Hint)
    with pytest.raises(TypeError):
        hint.parameters["n"] = 4  # type: ignore[index]


def test_read_hints_uses_the_given_rules() -> None:
    rules = parse_hint_rules(
        '{"rules": [{"name": "rank", "phrases": ["rank"],'
        ' "hints": [{"operator": "order_by", "parameters": {"direction": "DESC"}}]}]}'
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
