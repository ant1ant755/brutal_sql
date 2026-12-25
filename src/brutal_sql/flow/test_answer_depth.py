"""Unit tests for deeper_matches_of (ANT-128); no database or model.

It runs on the in-memory PreparedSchema of the ANT-74 tests with the fake
encoder: these tests check the wiring (full ranking -> deeper_matches),
not which candidate the real model ranks where.
"""

import pytest

from brutal_sql.flow import answer_depth
from brutal_sql.flow.answer_depth import deeper_matches_of
from brutal_sql.flow.test_answer_question import PREPARED
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.pipeline_depth import DEFAULT_PER_OPERATOR, grouping_hints
from brutal_sql.scoring import retrieve

GROUPED = "latest 2 rows per customer"


def top_of(question: str, k: int = 3) -> list:
    """Return the retrieved top-k of question on PREPARED."""
    return retrieve(
        question,
        PREPARED.index,
        PREPARED.candidates,
        k,
        encoder=PREPARED.encoder,
        cache=PREPARED.cache,
    )


def test_a_question_without_a_group_never_builds_the_full_ranking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_ranking(*args: object, **kwargs: object) -> list:
        raise AssertionError("the full ranking must not be built")

    question = "latest 2 rows"
    top = top_of(question)
    monkeypatch.setattr(answer_depth, "retrieve", no_ranking)
    assert deeper_matches_of(PREPARED, question, top, read_hints(question), []) == []


def test_a_grouped_question_ranks_every_candidate_and_stays_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[int] = []

    def counting(*args: object, **kwargs: object) -> list:
        asked.append(args[3])
        return retrieve(*args, **kwargs)

    assert grouping_hints(GROUPED, read_hints(GROUPED))
    top = top_of(GROUPED)
    monkeypatch.setattr(answer_depth, "retrieve", counting)
    found = deeper_matches_of(PREPARED, GROUPED, top, read_hints(GROUPED), [])
    assert asked == [len(PREPARED.candidates)]
    top_ids = {match.candidate.candidate_id for match in top}
    assert all(match.candidate.candidate_id not in top_ids for match in found)
    assert len(found) <= DEFAULT_PER_OPERATOR * 3
    assert [match.rank for match in found] == sorted(match.rank for match in found)


def test_what_is_not_a_prepared_schema_is_refused() -> None:
    with pytest.raises(OperatorError, match="not a PreparedSchema"):
        deeper_matches_of("shop", GROUPED, [], read_hints(GROUPED), [])


@pytest.mark.parametrize(
    ("question", "hints"),
    [(None, []), (GROUPED, None), (GROUPED, ["latest"]), (GROUPED, "latest")],
)
def test_a_bad_question_or_bad_hints_are_refused(
    question: object, hints: object
) -> None:
    with pytest.raises(OperatorError, match="needs the question"):
        deeper_matches_of(PREPARED, question, [], hints, [])
