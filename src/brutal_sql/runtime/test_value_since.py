"""ANT-127: "since <date>" is from its start on (pair_since), and a verb
whose stem is a table word less one letter is a table word ("complained")."""

import datetime

import pytest

from brutal_sql.runtime import extract_values
from brutal_sql.runtime.operators.test_where import shop_graph
from brutal_sql.runtime.test_value_unclear_comparisons import TABLES
from brutal_sql.runtime.value_comparisons import pair_since
from brutal_sql.runtime.value_negations import is_table_word, table_word_of


def first_value(question: str):
    """Return the first value of the question on the shop graph."""
    return extract_values(question, shop_graph())[0]


@pytest.mark.parametrize(
    "question",
    ["orders since January 2026", "orders with no complaints since January 2026"],
)
def test_since_a_date_is_at_least_its_start(question: str) -> None:
    value = first_value(question)
    assert value.comparison == ">="
    assert value.comparison_words.text == "since"
    assert value.value.start == datetime.date(2026, 1, 1)


@pytest.mark.parametrize(
    ("question", "comparison"),
    [
        ("orders in January 2026", None),
        ("orders after January 2026", ">"),
        ("orders before January 2026", "<"),
    ],
)
def test_other_date_words_keep_their_pairing(
    question: str, comparison: str | None
) -> None:
    assert first_value(question).comparison == comparison


def test_pair_since_leaves_numbers_and_paired_values() -> None:
    number = first_value("orders since 7")
    assert pair_since("orders since 7", number) == number
    after = first_value("orders after January 2026")
    assert pair_since("orders since after January 2026", after) == after


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("complained", "complaint"),
        ("ordered", "order"),
        ("complaints", "complaint"),
        ("placed", None),
        ("priced", None),
        ("orderly", None),
        ("itemed", "item"),
    ],
)
def test_table_word_of_a_verb(word: str, expected: str | None) -> None:
    assert table_word_of(word, TABLES) == expected
    assert is_table_word(word, TABLES) is (expected is not None)


@pytest.mark.parametrize(
    "word", ["produced", "shipped", "employed", "supplied", "managed", "played"]
)
def test_an_ordinary_verb_is_no_table_word(word: str) -> None:
    """Only VERB_TABLE_WORDS stand for a table word they do not spell out:
    "produced" is no product, "shipped" no shipper."""
    tables = frozenset({"product", "shipper", "employee", "supplier", "manager"})
    assert table_word_of(word, tables | {"player", "complaint"}) is None
    assert not is_table_word(word, tables)


def test_complained_needs_a_complaint_table() -> None:
    assert table_word_of("complained", frozenset({"complaint"})) == "complaint"
    assert table_word_of("complained", frozenset({"order"})) is None
