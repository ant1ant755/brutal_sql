"""Tests for superlatives, claimed hints and the pipeline contract (ANT-97)."""

import pytest

from brutal_sql.runtime import OperatorError, OperatorRegistry, read_hints
from brutal_sql.runtime.operators import (
    AggFillOperator,
    agg_hint_words,
    is_superlative,
)
from brutal_sql.runtime.operators.test_agg_choice import choose
from brutal_sql.runtime.operators.test_agg_fill import (
    AMOUNT_BY_COUNTRY,
    shop_graph,
)
from brutal_sql.runtime.operators.test_agg_fill_negative import PLAIN

EXPANDED = ("SUM", "AVG", "MIN", "MAX")


def versions(question: str) -> list[tuple[str, int]]:
    """Return (variant, number of order hints) for each version."""
    found = AggFillOperator(shop_graph()).versions(
        AMOUNT_BY_COUNTRY, {"question": question}
    )
    return [(version.variant, len(version.order_hints)) for version in found]


def test_the_most_and_the_least_are_superlatives() -> None:
    words = agg_hint_words(read_hints("who spent the most and the least"))
    assert [is_superlative(word) for word in words] == [False, True, True]


@pytest.mark.parametrize("question", ["first", "latest", "largest", "highest"])
def test_words_without_n_are_not_superlatives(question: str) -> None:
    (word,) = agg_hint_words(read_hints(question))
    assert word.order_hint is not None
    assert is_superlative(word) is False


def test_orders_per_country_in_the_first_quarter_keep_min_and_no_order() -> None:
    assert versions("orders per country in the first quarter") == [("min", 0)]


def test_latest_and_largest_keep_max_and_no_order() -> None:
    assert versions("latest orders per country") == [("max", 0)]
    assert versions("largest orders per country") == [("max", 0)]


def test_one_hint_word_fills_only_the_column_it_qualifies() -> None:
    assert choose("average price and quantity") == [("AVG",), EXPANDED]
    assert choose("total quantity and price") == [EXPANDED, ("SUM",)]


def test_a_hint_before_both_names_still_fills_its_own_column() -> None:
    assert choose("average price and average quantity") == [("AVG",), ("AVG",)]


def test_has_versions_is_true_for_several_versions() -> None:
    operator = AggFillOperator(shop_graph())
    parameters = {"question": "which customer spent the most"}
    assert operator.has_versions(AMOUNT_BY_COUNTRY, parameters) is True
    assert operator.applies_to(AMOUNT_BY_COUNTRY, parameters) is False


def test_has_versions_is_false_without_agg_slots() -> None:
    operator = AggFillOperator(shop_graph())
    assert operator.has_versions(PLAIN, {"question": "total amount"}) is False


def test_registry_helper_never_drops_an_ordering() -> None:
    registry = OperatorRegistry()
    registry.register(AggFillOperator(shop_graph()))
    parameters = {"question": "which customer spent the most"}
    found = registry.apply_if_applicable("agg_fill", AMOUNT_BY_COUNTRY, parameters)
    assert found is None
    built = registry.get("agg_fill").apply_all(AMOUNT_BY_COUNTRY, parameters)
    assert [len(version.order_hints) for _, version in built] == [1, 0]


def test_functions_with_a_key_that_is_not_a_string_raise() -> None:
    operator = AggFillOperator(shop_graph())
    with pytest.raises(OperatorError, match="by their ids"):
        operator.versions(AMOUNT_BY_COUNTRY, {"functions": {1: "SUM", "agg1": "SUM"}})


def test_a_single_version_with_an_ordering_is_not_applied_directly() -> None:
    operator = AggFillOperator(shop_graph())
    parameters = {"question": "which country has the maximum spend, the most"}
    (version,) = operator.versions(AMOUNT_BY_COUNTRY, parameters)
    assert version.variant == "max" and len(version.order_hints) == 1
    assert operator.applies_to(AMOUNT_BY_COUNTRY, parameters) is False
    with pytest.raises(OperatorError, match="use apply_all"):
        operator.rewrite(AMOUNT_BY_COUNTRY, parameters)


def test_a_single_plain_version_still_applies() -> None:
    operator = AggFillOperator(shop_graph())
    parameters = {"question": "largest total amount per country"}
    assert operator.applies_to(AMOUNT_BY_COUNTRY, parameters) is True
