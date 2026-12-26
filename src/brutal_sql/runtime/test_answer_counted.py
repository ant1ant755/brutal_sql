"""Tests for answer_counted (ANT-134): a counted question's groups are its
subject's rows."""

import dataclasses

import pytest

from brutal_sql.runtime.answer import AnswerError
from brutal_sql.runtime.answer_counted import groups_other_rows
from brutal_sql.runtime.operators.test_compare_grouped import LEFT_COUNT
from brutal_sql.runtime.operators.test_ratio import (
    COUNT_BY_COUNTRY,
    ORDERS_WITH_COMPLAINTS,
    shop_graph,
)
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.runtime.test_answer_totals import version_of
from brutal_sql.scoring.retrieve import Match

GRAPH = shop_graph()
BY_KEY = dataclasses.replace(
    LEFT_COUNT,
    sql_template=LEFT_COUNT.sql_template.replace(
        '"customer"."country"', '"customer"."id"'
    ),
)
BY_AMOUNT = dataclasses.replace(
    LEFT_COUNT,
    sql_template=LEFT_COUNT.sql_template.replace(
        'GROUP BY "customer"."country"', 'GROUP BY "orders"."total_amount"'
    ),
)


def plain_version(candidate: object) -> Version:
    """Return a version with no steps over candidate."""
    return Version(candidate, (Match(candidate, 0.5, 1),), ())  # type: ignore


def test_groups_that_are_rows_of_the_subject_are_kept() -> None:
    assert not groups_other_rows(plain_version(LEFT_COUNT), "customer", GRAPH)
    assert not groups_other_rows(plain_version(BY_KEY), "customer", GRAPH)
    assert not groups_other_rows(plain_version(COUNT_BY_COUNTRY), "customer", GRAPH)


def test_no_subject_or_no_aggregation_is_never_refused() -> None:
    assert not groups_other_rows(plain_version(BY_AMOUNT), None, GRAPH)
    row_level = version_of('SELECT "orders"."id"\nFROM "shop"."orders" AS "orders"')
    assert not groups_other_rows(row_level, "orders", GRAPH)


@pytest.mark.parametrize(
    ("candidate", "subject"),
    [
        (LEFT_COUNT, "orders"),
        (BY_AMOUNT, "orders"),
        (ORDERS_WITH_COMPLAINTS, "orders"),
        (LEFT_COUNT, "products"),
    ],
)
def test_groups_of_other_rows_are_refused(candidate: object, subject: str) -> None:
    assert groups_other_rows(plain_version(candidate), subject, GRAPH)


def test_a_group_column_the_subject_does_not_have_is_refused() -> None:
    graph = shop_graph()
    unknown = dataclasses.replace(
        LEFT_COUNT,
        sql_template=LEFT_COUNT.sql_template.replace(
            '"customer"."country"', '"customer"."joined_at"'
        ),
    )
    assert groups_other_rows(plain_version(unknown), "customer", graph)


@pytest.mark.parametrize(
    ("version", "subject", "graph"),
    [
        ("version", "customer", GRAPH),
        (None, "customer", GRAPH),
        (plain_version(LEFT_COUNT), 7, GRAPH),
        (plain_version(LEFT_COUNT), "customer", None),
    ],
)
def test_wrong_input_raises(version: object, subject: object, graph: object) -> None:
    with pytest.raises(AnswerError):
        groups_other_rows(version, subject, graph)  # type: ignore[arg-type]
