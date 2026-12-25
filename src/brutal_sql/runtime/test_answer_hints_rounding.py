"""ANT-107 review: a score just under min_score never reads as reaching it."""

import pytest

from brutal_sql.runtime.answer import ScoredVersion
from brutal_sql.runtime.answer_hints import refusal_reason
from brutal_sql.runtime.test_answer_hints import facts, scored


@pytest.mark.parametrize(
    ("best", "shown"), [(0.2996, "0.29"), (0.29, "0.29"), (0.1, "0.10"), (0.0, "0.00")]
)
def test_a_retrieval_score_under_the_threshold_is_rounded_down(
    best: float, shown: str
) -> None:
    reason = refusal_reason(facts(best_score=best))
    assert reason.startswith(f"no candidate above 0.3 (best {shown});"), reason


def test_a_re_scored_score_under_the_threshold_is_rounded_down() -> None:
    reason = refusal_reason(facts(scored=scored(("orders.", 0.2999))))
    assert reason.startswith("no version above 0.3 after re-scoring (best 0.29)")


def test_a_negative_score_is_rounded_down_too() -> None:
    version = scored(("orders.", 0.5))[0].version
    reason = refusal_reason(facts(scored=[ScoredVersion(version, -0.051)]))
    assert "(best -0.06)" in reason, reason
