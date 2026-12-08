"""Definition of done for ANT-78: the "Ask" page on joins_shop.

Runs the real page with AppTest against the Docker Postgres, with the fake
encoder (no model download) and a temporary work folder. Never skipped:
start the database with `docker compose up -d`.
"""

from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from streamlit.testing.v1 import AppTest

from brutal_sql.candidates import Candidate, Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED, CANNOT_ANSWER
from brutal_sql.flow.prepared_schema import prepare_schema
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.ui import ask_page
from brutal_sql.ui.test_ask_page import RUN_TIMEOUT, open_page, table_rows

pytestmark = pytest.mark.postgres

CAPS = Caps(2, 1, 0, 0, MAX_CANDIDATES)


@pytest.fixture
def work_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Use the fake encoder and keep every file in a temporary folder."""
    monkeypatch.setattr(ask_page, "load_encoder", FakeEncoder)
    monkeypatch.setattr(ask_page, "DEFAULT_WORK_FOLDER", tmp_path / "default")
    return tmp_path


def candidates_of(settings: ConnectionSettings, folder: Path) -> list[Candidate]:
    """The candidates the page builds for joins_shop at CAPS."""
    prepared = prepare_schema(
        settings,
        "joins_shop",
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=CAPS,
        encoder=FakeEncoder(),
    )
    return prepared.candidates


def asked(question: str, folder: Path, min_score: float = 0.3) -> AppTest:
    """The page after asking question on joins_shop at CAPS."""
    page = open_page()
    page.text_input(key="ask_schema").input("joins_shop")
    page.text_input(key="ask_annotations").input(str(ANNOTATIONS_FILE))
    page.text_input(key="ask_work_folder").input(str(folder))
    for name, value in zip(CAPS._fields[:4], CAPS):
        page.number_input(key=f"ask_{name}").set_value(value)
    page.number_input(key="ask_min_score").set_value(min_score)
    page.text_input(key="ask_question").input(question)
    page.button(key="ask").click()
    return page.run(timeout=RUN_TIMEOUT)


def row_count(settings: ConnectionSettings, sql: str) -> int:
    """How many rows sql returns on the local test database."""
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            return len(connection.execute(text(sql)).all())
    finally:
        engine.dispose()


def test_a_candidate_sentence_lists_that_candidate_first(
    joins_shop_schema: ConnectionSettings, work_folder: Path
) -> None:
    candidates = candidates_of(joins_shop_schema, work_folder)
    question = candidates[len(candidates) // 2].sentence
    page = asked(question, work_folder)
    assert not page.error and not page.exception
    assert page.metric[0].value == ANSWERED
    first = table_rows(page)[0]
    assert first["Rank"] == 1 and first["Sentence"] == question
    assert first["Score"] == "1.000"


def test_a_below_threshold_question_cannot_answer_but_lists_matches(
    joins_shop_schema: ConnectionSettings, work_folder: Path
) -> None:
    page = asked("what is the weather today", work_folder, min_score=1.0)
    assert not page.error and not page.exception
    assert page.metric[0].value == CANNOT_ANSWER
    assert len(table_rows(page)) == 10
    assert not [button for button in page.button if button.key == "ask_run"]


def test_running_the_best_match_shows_its_rows(
    joins_shop_schema: ConnectionSettings, work_folder: Path
) -> None:
    candidates = candidates_of(joins_shop_schema, work_folder)
    sentences = [candidate.sentence for candidate in candidates]
    best = next(
        candidate
        for candidate in candidates
        if sentences.count(candidate.sentence) == 1
        and row_count(joins_shop_schema, candidate.sql_template) > 0
    )
    page = asked(best.sentence, work_folder)
    page.button(key="ask_run").click()
    page = page.run(timeout=RUN_TIMEOUT)
    assert not page.error and not page.exception
    expected = min(20, row_count(joins_shop_schema, best.sql_template))
    assert len(page.dataframe) == 1 and len(page.dataframe[0].value) == expected


def test_an_unknown_schema_shows_the_error_without_credentials(
    joins_shop_schema: ConnectionSettings, work_folder: Path
) -> None:
    page = open_page()
    page.text_input(key="ask_schema").input("no_such_schema")
    page.text_input(key="ask_annotations").input(str(ANNOTATIONS_FILE))
    page.text_input(key="ask_question").input("customers")
    page.button(key="ask").click()
    page = page.run(timeout=RUN_TIMEOUT)
    assert not page.exception and not page.table
    message = page.error[0].value
    assert "no_such_schema" in message and "not found" in message
    secrets = (joins_shop_schema.username, joins_shop_schema.password)
    assert not any(secret in message for secret in secrets), "credentials shown"
