"""ANT-127: the helpers of answer_with_operators (answer_operate)."""

import logging

import pytest

from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_operate import log_choice, require_limits
from brutal_sql.runtime.pipeline_model import PipelineLimits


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
