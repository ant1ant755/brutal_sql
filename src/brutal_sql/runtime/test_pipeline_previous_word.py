"""Tests for the pipeline's window stage on the word after "previous" and on
a "their" day gap's subject (ANT-133), on the hand-built shop graph."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import OperatorRegistry, extract_values, read_hints
from brutal_sql.runtime.answer import covers_hints, covers_values
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.test_window import ORDERS, shop_graph
from brutal_sql.runtime.operators.test_window_subject import ORDERS_OF_CUSTOMERS
from brutal_sql.runtime.operators.where import WhereOperator
from brutal_sql.runtime.pipeline import expand_candidates
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.runtime.pipeline_steps import (
    pipeline_registry,
    window_stage_readings_of,
)
from brutal_sql.scoring.retrieve import Match

GRAPH = shop_graph()


def expand(question: str, candidate: Candidate = ORDERS) -> list[Version]:
    """Return the pipeline's versions of candidate for the question."""
    hints = read_hints(question)
    values = extract_values(question, GRAPH, hints)
    return expand_candidates(
        question, [Match(candidate, 0.5, 1)], hints, values, graph=GRAPH
    )


def covering(question: str, candidate: Candidate = ORDERS) -> list[Version]:
    """Return the versions that use every hint and number of the question."""
    hints = read_hints(question)
    values = extract_values(question, GRAPH, hints)
    return [
        version
        for version in expand(question, candidate)
        if covers_hints(version, hints) and covers_values(version, values)
    ]


@pytest.mark.parametrize(
    "question",
    [
        "time since previous holiday",
        "orders with time since previous holiday",
        "orders with time since last holiday per customer",
        "orders with time since previous visit",
    ],
)
def test_previous_and_a_word_that_names_nothing_gets_no_window(question: str) -> None:
    versions = expand(question)
    assert versions
    assert not any("window" in version.operators for version in versions)
    assert not covering(question)


@pytest.mark.parametrize(
    "question",
    [
        "orders with time since previous placed order",
        "orders with time since last purchase",
        "orders with days since previous date",
        "orders with time since previous order per customer",
    ],
)
def test_previous_and_a_row_word_keeps_its_window(question: str) -> None:
    (version,) = covering(question)
    assert version.operators == ("window",)


def test_the_subject_gives_the_per_customer_day_gap() -> None:
    question = "customers who ordered more than 30 days after their previous order"
    (version,) = covering(question, ORDERS_OF_CUSTOMERS)
    assert version.operators == ("window",)
    assert dict(version.bound_values) == {"value1": 30}
    assert 'PARTITION BY "orders"."customer_id"' in version.candidate.sql_template
    assert not covering(question, ORDERS)


class NotAWindow(WhereOperator):
    """A WHERE operator registered under the window's name."""

    name = "window"


def test_the_readings_need_an_operator_that_reads_the_word() -> None:
    registry = OperatorRegistry()
    registry.register(NotAWindow(GRAPH))
    question = "orders with time since previous order"
    hints = read_hints(question)
    with pytest.raises(OperatorError, match="hint_names_a_row"):
        window_stage_readings_of(registry, hints, question, ())
    readings = window_stage_readings_of(pipeline_registry(GRAPH), hints, question, ())
    assert len(readings) == 1
