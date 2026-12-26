"""Tests that a hint the deeper path never applies keeps it out (ANT-130).

"spent" is an agg_fill SUM phrase. A deeper version applies only the
grouping hint, so a question holding the word of another hint would lose
it: nothing deeper is used.
"""

import pytest

from brutal_sql.runtime.test_pipeline_depth import (
    COMPLAINTS,
    CUSTOMERS,
    LATEST_2,
    ORDER_AMOUNTS,
    ORDERS,
    deeper,
    ids,
)


@pytest.mark.parametrize(
    "question",
    [
        "latest 2 orders spent per customer",
        "latest 2 orders per customer spent",
        "most recent 2 orders spent per customers",
        "latest 2 orders sum per customer",
        "latest 2 orders per customer overall",
        "latest order per customer spent",
    ],
)
def test_the_word_of_another_hint_means_nothing_deeper(question: str) -> None:
    assert deeper(question, 1, CUSTOMERS, ORDERS, ORDER_AMOUNTS) == []


@pytest.mark.parametrize(
    "question",
    [
        LATEST_2,
        "latest order per customer",
        "most recent order per customer",
        "the 2 most recent orders per customer",
        "show the latest 2 orders per customer",
        "latest 2 orders for each customer",
    ],
)
def test_words_of_the_grouping_hint_alone_still_go_deeper(question: str) -> None:
    """ "latest" is also an agg_fill MAX word, but a word of the grouping
    hint too."""
    assert ids(deeper(question, 1, CUSTOMERS, ORDERS)) == ["orders"]


def test_complaints_per_order_never_go_deeper() -> None:
    assert deeper("last 2 complaints per order", 1, CUSTOMERS, COMPLAINTS) == []
