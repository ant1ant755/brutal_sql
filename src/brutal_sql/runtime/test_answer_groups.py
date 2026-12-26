"""Tests that a "per <group>" question is never one ungrouped number (ANT-130)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.answer import AnswerError, ScoredVersion
from brutal_sql.runtime.answer_groups import (
    averages_per_named_row,
    drops_grouping,
    is_ungrouped_aggregate,
    per_group_phrases,
)
from brutal_sql.runtime.answer_hints import refusal_reason
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.runtime.test_answer_hints import facts
from brutal_sql.scoring.retrieve import Match

FROM_ORDERS = 'FROM "shop"."customer" AS "customer"\nJOIN "shop"."orders" AS "orders"'
MAX_AMOUNT = f'SELECT MAX("orders"."total_amount") AS "agg1"\n{FROM_ORDERS}'
AVERAGE_AMOUNT = 'SELECT AVG("orders"."total_amount") AS "agg1"\nFROM "shop"."orders"'
GROUPED_MAX = (
    'SELECT "orders"."customer_id", MAX("orders"."total_amount") AS "agg1"\n'
    f'{FROM_ORDERS}\nGROUP BY "orders"."customer_id"'
)
RANKED = (
    "SELECT * FROM (\n"
    'SELECT "orders"."id", ROW_NUMBER() OVER (PARTITION BY "orders"."customer_id" '
    'ORDER BY "orders"."ordered_at" DESC NULLS LAST) AS "rn"\n'
    'FROM "shop"."orders" AS "orders"\n) AS "ranked"'
)
ROWS = 'SELECT "orders"."id", "orders"."total_amount"\nFROM "shop"."orders"'


def version_of(sql: str) -> Version:
    """Return a runnable version whose SQL is sql."""
    candidate = Candidate(
        candidate_id=f"v/{hash(sql)}",
        sentence="orders.",
        sql_template=sql,
        slots=(),
        tree_key="orders[]",
        shape_id="",
        output_columns=("agg1",),
    )
    return Version(candidate, (Match(candidate, 0.5, 1),), ())


@pytest.mark.parametrize(
    ("question", "phrases"),
    [
        ("latest total amount per customer", ("per customer",)),
        ("how much did each customer spend on their latest order", ("each customer",)),
        ("total amount for every customer", ("for every customer",)),
        ("latest total amount", ()),
        ("number of orders by customer", ()),
    ],
)
def test_per_group_phrases_are_the_hint_rules_own(
    question: str, phrases: tuple[str, ...]
) -> None:
    assert per_group_phrases(question) == phrases


def test_per_group_phrases_refuses_what_is_not_text() -> None:
    with pytest.raises(AnswerError, match="question must be a string"):
        per_group_phrases(3)  # type: ignore[arg-type]


def test_one_aggregate_over_all_rows_is_ungrouped() -> None:
    assert is_ungrouped_aggregate(version_of(MAX_AMOUNT))
    assert is_ungrouped_aggregate(version_of(AVERAGE_AMOUNT))


@pytest.mark.parametrize("sql", [GROUPED_MAX, RANKED, ROWS])
def test_a_grouping_a_window_or_plain_rows_is_not_ungrouped(sql: str) -> None:
    assert not is_ungrouped_aggregate(version_of(sql))


def test_is_ungrouped_aggregate_refuses_what_is_not_a_version() -> None:
    with pytest.raises(AnswerError, match="needs a Version"):
        is_ungrouped_aggregate("SELECT 1")  # type: ignore[arg-type]


def test_a_per_group_question_answered_by_one_number_drops_its_grouping() -> None:
    assert drops_grouping(version_of(MAX_AMOUNT), ("per customer",))
    assert drops_grouping(version_of(AVERAGE_AMOUNT), ("per customer",))


def test_no_phrase_a_grouping_or_an_average_per_named_row_keeps_it() -> None:
    assert not drops_grouping(version_of(MAX_AMOUNT), ())
    assert not drops_grouping(version_of(GROUPED_MAX), ("per customer",))
    assert not drops_grouping(version_of(AVERAGE_AMOUNT), ("per order",))
    assert not drops_grouping(version_of(AVERAGE_AMOUNT), ("for each orders",))


def test_drops_grouping_refuses_bad_phrases() -> None:
    with pytest.raises(AnswerError, match="tuple of strings"):
        drops_grouping(version_of(MAX_AMOUNT), ["per customer"])  # type: ignore
    with pytest.raises(AnswerError, match="needs a Version"):
        drops_grouping("SELECT 1", ("per customer",))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("sql", "phrases", "expected"),
    [
        (AVERAGE_AMOUNT, ("per order",), True),
        ('SELECT AVG("order_items"."quantity") AS "agg1"', ("per order",), True),
        (AVERAGE_AMOUNT, ("per customer",), False),
        (MAX_AMOUNT, ("per order",), False),
        (
            'SELECT AVG("orders"."total_amount"), SUM("orders"."total_amount")',
            ("per order",),
            False,
        ),
        (ROWS, ("per order",), False),
    ],
)
def test_only_an_average_of_the_named_table_is_one_number_by_design(
    sql: str, phrases: tuple[str, ...], expected: bool
) -> None:
    assert averages_per_named_row(sql, phrases) is expected


def test_the_refusal_names_the_unused_group() -> None:
    reason = refusal_reason(
        facts(
            scored=[ScoredVersion(version_of(MAX_AMOUNT), 0.7)],
            groups=("per customer",),
        )
    )
    assert reason.startswith(
        'the closest version leaves "per customer" unused: it is one number'
    )


def test_a_grouped_answer_gives_no_group_refusal() -> None:
    grouped = facts(
        scored=[ScoredVersion(version_of(GROUPED_MAX), 0.7)], groups=("per customer",)
    )
    with pytest.raises(AnswerError, match="no refusal cause"):
        refusal_reason(grouped)
