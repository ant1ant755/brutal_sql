"""The dropped-filter guard runs only on names the mirror fix opened (ANT-132).

Review round 1: a guard on every share refused filler phrases main answers
("by country in our shop"). It now runs only where the group is named by a
bare name that counted as shared while mirror copies counted.
"""

import pytest

from brutal_sql.runtime.operators.ratio_day import groups_by_day
from brutal_sql.runtime.operators.ratio_filters import (
    drops_a_filter,
    drops_mirror_opened_filter,
    opens_by_mirror_fix,
)
from brutal_sql.runtime.operators.ratio_group_words import (
    group_phrase,
    group_phrase_names,
    is_shared,
)
from brutal_sql.runtime.operators.test_ratio_group_words import (
    COUNTRY,
    GRAPH,
    ORDERED_AT,
)
from brutal_sql.runtime.operators.test_ratio_mirror_words import STAFF, name_of

EMPLOYEE_NAME = name_of("employee")
FILLER = [
    "share of total amount by country in our shop",
    "share of total amount by country in the shop",
    "share of total amount by country in our store",
    "share of total amount by country for the report",
    "share of total amount by country at the moment",
    "share of total amount by country in a table",
    "share of quantity by country in our shop",
    "share of quantity by country for me",
    "share of quantity by country at a glance",
    "share of quantity by country in this database",
    "share of quantity by country in total",
]


@pytest.mark.parametrize("question", FILLER)
def test_filler_after_a_group_main_named_is_no_dropped_filter(question: str) -> None:
    assert not opens_by_mirror_fix(GRAPH, question, COUNTRY)
    assert not drops_mirror_opened_filter(GRAPH, question, COUNTRY)


@pytest.mark.parametrize(
    "question",
    [
        "share of employees by name in sales",
        "share of employees in sales by name",
        "share of employees by names for 2026",
        "share of employees per name with bonuses",
    ],
)
def test_a_filter_on_a_name_the_mirror_fix_opened_is_dropped(question: str) -> None:
    assert opens_by_mirror_fix(STAFF, question, EMPLOYEE_NAME)
    assert drops_mirror_opened_filter(STAFF, question, EMPLOYEE_NAME)


@pytest.mark.parametrize(
    "question",
    [
        "share of employees by name",
        "share of employees by names",
        "share of employees for each name",
        "share of employees by name in percent",
        "share of employees by name of the employee",
    ],
)
def test_a_name_the_mirror_fix_opened_without_a_filter_is_kept(question: str) -> None:
    assert opens_by_mirror_fix(STAFF, question, EMPLOYEE_NAME)
    assert not drops_mirror_opened_filter(STAFF, question, EMPLOYEE_NAME)


def test_a_qualified_name_main_took_is_not_guarded() -> None:
    question = "share of employees by employee name in sales"
    assert drops_a_filter(STAFF, question)
    assert not opens_by_mirror_fix(STAFF, question, EMPLOYEE_NAME)
    assert not drops_mirror_opened_filter(STAFF, question, EMPLOYEE_NAME)


def test_with_copies_counts_mirror_copies_as_before() -> None:
    assert is_shared(STAFF, "name", EMPLOYEE_NAME, with_copies=True)
    assert not is_shared(STAFF, "name", EMPLOYEE_NAME)
    assert "name" not in group_phrase_names(STAFF, EMPLOYEE_NAME, with_copies=True)
    assert group_phrase(STAFF, "share by name", EMPLOYEE_NAME, with_copies=True) is None
    assert group_phrase(STAFF, "share by name", EMPLOYEE_NAME) is not None


@pytest.mark.parametrize(
    "question",
    [
        "share of quantity by order date?",
        "share by order date, please",
        "by order date.",
    ],
)
def test_day_grouping_reads_the_name_not_what_follows(question: str) -> None:
    assert groups_by_day(GRAPH, question, ORDERED_AT)
