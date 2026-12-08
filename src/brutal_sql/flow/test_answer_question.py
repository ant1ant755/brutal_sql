"""Unit tests for answer and answer_question (ANT-74); no database needed.

answer runs on a PreparedSchema made in memory from the small shop graph of
the candidate tests and the fake encoder. Bad input to answer_question is
refused before any connection is made, so its settings point nowhere.
"""

from pathlib import Path

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import ANSWERED, Answer, answer, answer_question
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.scoring.test_index import CANDIDATES, GRAPH
from brutal_sql.scoring.test_retrieve import make_index

NOWHERE = ConnectionSettings("127.0.0.1", 1, "no_database", "no_schema")
PREPARED = PreparedSchema(
    "shop", GRAPH, CANDIDATES, make_index(CANDIDATES), FakeEncoder(), None
)


def ask(question: object, k: object = 3, folder: Path = Path(".")) -> Answer:
    return answer_question(
        NOWHERE,
        "shop",
        question,  # type: ignore[arg-type]
        k,  # type: ignore[arg-type]
        annotations_file=Path("missing.json"),
        work_folder=folder,
        encoder=FakeEncoder(),
    )


def test_answer_gives_the_matching_candidate_first() -> None:
    target = CANDIDATES[3]
    result = answer(PREPARED, target.sentence, 4)
    assert isinstance(result, Answer)
    assert result.status == ANSWERED
    assert len(result.matches) == 4
    assert result.matches[0].candidate.sentence == target.sentence
    assert result.matches[0].score == pytest.approx(1.0, abs=1e-6)


def test_answer_many_questions_on_one_prepared_schema() -> None:
    first = answer(PREPARED, CANDIDATES[0].sentence, 1).matches[0]
    last = answer(PREPARED, CANDIDATES[-1].sentence, 1).matches[0]
    assert first.candidate.sentence == CANDIDATES[0].sentence
    assert last.candidate.sentence == CANDIDATES[-1].sentence


def test_answer_needs_a_prepared_schema() -> None:
    with pytest.raises(ProcessingError, match="not a PreparedSchema"):
        answer("shop", "orders")  # type: ignore[arg-type]


@pytest.mark.parametrize("question, k", [("", 3), ("orders", 0)])
def test_answer_wraps_a_bad_question_or_k(question: str, k: int) -> None:
    with pytest.raises(ProcessingError, match="cannot answer on schema 'shop'"):
        answer(PREPARED, question, k)


@pytest.mark.parametrize("question", ["", "  ", None])
def test_empty_question_is_refused_before_any_database_work(question: object) -> None:
    with pytest.raises(ProcessingError, match="question must be a non-empty string"):
        ask(question)


@pytest.mark.parametrize("k", [0, -2, False, 2.0])
def test_k_below_one_is_refused_before_any_database_work(k: object) -> None:
    with pytest.raises(ProcessingError, match="k must be an integer of at least 1"):
        ask("customers who never placed an order", k)


def test_missing_work_folder_is_refused_before_any_database_work(
    tmp_path: Path,
) -> None:
    with pytest.raises(ProcessingError, match="is not a folder"):
        ask("orders", folder=tmp_path / "missing")
