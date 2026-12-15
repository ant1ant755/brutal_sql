"""Tests for the partition modifier of the hints: "each / per / for every" (ANT-93)."""

import pytest

from brutal_sql.runtime import read_hints
from brutal_sql.runtime.test_hints import found


def test_design_doc_example_most_recent_three_orders_for_each_customer() -> None:
    assert found("Most recent three orders for each customer") == [
        ("order_limit", {"direction": "DESC", "n": 3}),
        ("top_n_per_group", {"direction": "DESC", "n": 3, "partition": "customer"}),
    ]


def test_partition_is_added_to_window_and_per_group_compare_hints() -> None:
    assert found("running total of sales per customer") == [
        ("window", {"kind": "running_total", "partition": "customer"}),
    ]
    assert found("price above average for every category") == [
        ("compare_overall", {"comparison": ">", "function": "AVG"}),
        (
            "compare_group",
            {"comparison": ">", "function": "AVG", "partition": "category"},
        ),
    ]


def test_partition_alone_gives_no_hint() -> None:
    assert read_hints("sales per region") == []


def test_nearest_partition_is_used() -> None:
    hints = read_hints("per store, top 2 products; the running total per region")
    partitions = {hint.operator: hint.parameters.get("partition") for hint in hints}
    assert partitions == {
        "order_limit": None,
        "top_n_per_group": "store",
        "window": "region",
    }


@pytest.mark.parametrize(
    ("question", "partition"),
    [
        ("top 2 orders for each of the customers", "customers"),
        ("top 2 orders each of the stores", "stores"),
        ("top 2 orders for every Store", "store"),
    ],
)
def test_partition_skips_stopwords(question: str, partition: str) -> None:
    (per_group,) = [h for h in read_hints(question) if h.operator == "top_n_per_group"]
    assert per_group.parameters["partition"] == partition


@pytest.mark.parametrize(
    "question",
    ["top 2 sales per the region", "top 2 sales per an hour", "top 2 for each of"],
)
def test_stopword_is_never_the_partition(question: str) -> None:
    (per_group,) = [h for h in read_hints(question) if h.operator == "top_n_per_group"]
    assert "partition" not in per_group.parameters
