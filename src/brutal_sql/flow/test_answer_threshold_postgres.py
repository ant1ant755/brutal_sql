"""Definition of done for ANT-75 on joins_shop, with the real model.

The schema is prepared once with small caps (132 candidates, about a second
to embed with all-MiniLM-L6-v2) and then asked two questions. A probe with
the default caps (86,860 candidates) gave the same best score for the
unrelated question (0.097), so small caps do not make the test easier.
Never skipped: start the database with `docker compose up -d`.
"""

from pathlib import Path

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import (
    ANSWERED,
    CANNOT_ANSWER,
    Answer,
    answer,
    answer_question,
)
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.test_answer_question_postgres import SMALL_CAPS
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.scoring import DEFAULT_MIN_SCORE, MiniLMEncoder
from brutal_sql.scoring.test_embedder import FakeEncoder

pytestmark = pytest.mark.postgres

UNRELATED = "what is the weather today"


@pytest.fixture(scope="module")
def prepared_joins_shop(
    joins_shop_schema: ConnectionSettings, tmp_path_factory: pytest.TempPathFactory
) -> PreparedSchema:
    """joins_shop with small caps, embedded with the real model."""
    return prepare_schema(
        joins_shop_schema,
        "joins_shop",
        annotations_file=ANNOTATIONS_FILE,
        work_folder=tmp_path_factory.mktemp("ant75"),
        caps=SMALL_CAPS,
        encoder=MiniLMEncoder(),
    )


def test_real_model_cannot_answer_the_weather(
    prepared_joins_shop: PreparedSchema,
) -> None:
    result = answer(prepared_joins_shop, UNRELATED, 3)
    assert result.status == CANNOT_ANSWER, result.best_score
    assert result.best_score is not None
    assert result.best_score < DEFAULT_MIN_SCORE - 0.1, "margin below 0.3 shrank"
    assert len(result.matches) == 3


def test_real_model_answers_a_question_about_the_schema(
    prepared_joins_shop: PreparedSchema,
) -> None:
    result = answer(prepared_joins_shop, "customers who never placed an order", 3)
    assert result.status == ANSWERED, result.best_score
    assert result.best_score is not None
    assert result.best_score >= DEFAULT_MIN_SCORE + 0.2, "margin above 0.3 shrank"
    assert len(result.matches) == 3


def ask(settings: ConnectionSettings, folder: Path, **options: object) -> Answer:
    """answer_question on joins_shop with small caps, for UNRELATED."""
    return answer_question(
        settings,
        "joins_shop",
        UNRELATED,
        3,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=SMALL_CAPS,
        **options,  # type: ignore[arg-type]
    )


def test_answer_question_uses_an_explicit_min_score(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    low = ask(joins_shop_schema, tmp_path, encoder=FakeEncoder(), min_score=0.0)
    high = ask(joins_shop_schema, tmp_path, encoder=FakeEncoder(), min_score=0.99)
    assert low.status == ANSWERED, low.best_score
    assert high.status == CANNOT_ANSWER, high.best_score
    assert high.matches == low.matches


def test_answer_question_without_min_score_uses_the_default(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    result = ask(joins_shop_schema, tmp_path, encoder=MiniLMEncoder())
    assert result.status == CANNOT_ANSWER, result.best_score
    assert len(result.matches) == 3
