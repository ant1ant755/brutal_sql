"""Tests for the words of readings that did not apply (ANT-106 review 2)."""

from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.pipeline_model import Step, Version
from brutal_sql.runtime.test_pipeline import ORDERS, expand
from brutal_sql.scoring.retrieve import Match

BASE = Match(ORDERS, 0.5, 1)
LATEST_5 = MatchedWords("latest 5", 0, 8)
MORE_THAN = MatchedWords("more than", 10, 19)


def test_a_phrase_another_step_used_is_covered() -> None:
    version = Version(
        ORDERS,
        (BASE,),
        (Step("order_limit", (LATEST_5,)),),
        missed_words=((LATEST_5,),),
    )
    assert version.covers_asked_words


def test_a_phrase_no_step_used_is_not_covered() -> None:
    version = Version(
        ORDERS,
        (BASE,),
        (Step("order_limit", (LATEST_5,)),),
        missed_words=((MORE_THAN,),),
    )
    assert not version.covers_asked_words


def test_a_missed_reading_with_no_words_is_never_covered() -> None:
    assert not Version(ORDERS, (BASE,), missed_words=((),)).covers_asked_words


def test_nothing_missed_is_covered() -> None:
    assert Version(ORDERS, (BASE,)).covers_asked_words


def test_latest_5_orders_order_limit_version_covers_top_n_words() -> None:
    versions = expand("latest 5 orders", ORDERS)
    (ordered,) = [v for v in versions if v.operators == ("order_limit",)]
    assert "top_n_per_group" in ordered.not_applicable
    assert ordered.missed_words, "the top-N reading's words are recorded"
    assert ordered.covers_asked_words
    (bare,) = [v for v in versions if v.operators == ()]
    assert not bare.covers_asked_words
