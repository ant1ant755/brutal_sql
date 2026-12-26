"""ANT-127: the helpers of answer_with_operators (answer_operate)."""

import logging
from types import SimpleNamespace

import pytest

from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_operate import (
    choose_fitting,
    is_safe_promotion,
    log_choice,
    require_limits,
)
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.runtime.answer import ScoredVersion, choose_version
from brutal_sql.runtime.answer_exists import CONTRADICTS, FITS, NAMED
from brutal_sql.runtime.pipeline_model import PipelineLimits
from brutal_sql.runtime.test_answer_exists import (
    COMPLAINT_ROWS,
    GRAPH,
    NO_COMPLAINTS,
    NO_ITEMS,
    PLAIN_ORDERS,
)


def test_require_limits_takes_none_or_pipeline_limits() -> None:
    require_limits(None)
    require_limits(PipelineLimits())


@pytest.mark.parametrize("limits", [3, "limits", {"max_operators": 2}])
def test_require_limits_refuses_anything_else(limits: object) -> None:
    with pytest.raises(ProcessingError, match="PipelineLimits"):
        require_limits(limits)


def test_log_choice_logs_no_choice(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="brutal_sql.flow.answer_question"):
        log_choice("shop", None, 0, "cannot_answer")
    assert "no version chosen" in caplog.text


def prepared_like() -> PreparedSchema:
    """Return a stand-in PreparedSchema: choose_fitting reads only graph."""
    return SimpleNamespace(graph=GRAPH)  # type: ignore[return-value]


def test_choose_fitting_promotes_a_named_not_exists() -> None:
    scored = [ScoredVersion(COMPLAINT_ROWS, 0.9), ScoredVersion(NO_COMPLAINTS, 0.7)]
    ordered, chosen, exists = choose_fitting(
        prepared_like(), "orders with no complaints", scored
    )
    assert chosen is not None and chosen.version is NO_COMPLAINTS
    assert exists == NAMED and ordered[-1].version is COMPLAINT_ROWS


def test_choose_fitting_refuses_an_unnamed_promotion_and_keeps_others() -> None:
    scored = [ScoredVersion(COMPLAINT_ROWS, 0.9), ScoredVersion(NO_ITEMS, 0.7)]
    _, chosen, exists = choose_fitting(
        prepared_like(), "orders with no complaints", scored
    )
    assert chosen is not None and exists == CONTRADICTS
    plain = [ScoredVersion(NO_ITEMS, 0.9), ScoredVersion(PLAIN_ORDERS, 0.8)]
    question = "orders costing more than 100 that have order items"
    _, chosen, exists = choose_fitting(prepared_like(), question, plain)
    assert chosen is not None and chosen.version is PLAIN_ORDERS and exists == FITS
    assert choose_fitting(prepared_like(), "orders", []) == ([], None, FITS)


def test_is_safe_promotion_needs_named_and_no_whole_table_aggregate() -> None:
    chosen = choose_version([ScoredVersion(NO_COMPLAINTS, 0.5)])
    assert is_safe_promotion(chosen, NAMED)
    assert not is_safe_promotion(chosen, FITS)
