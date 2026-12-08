"""Ask page tests from the ANT-78 review: the cache key and the work folder."""

import os
from pathlib import Path

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import ANSWERED
from brutal_sql.scoring import Match
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.ui import ask_page, ask_results
from brutal_sql.ui.test_ask_page import (
    PLAIN,
    SETTINGS,
    WITH_SLOT,
    answer_of,
    ask,
    fake_flow,
    open_page,
)


@pytest.fixture
def work_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point the default work folder at a temporary path; fake the settings."""
    folder = tmp_path / "work"
    monkeypatch.setattr(ask_page, "DEFAULT_WORK_FOLDER", folder)
    monkeypatch.setattr(ask_page, "load_encoder", FakeEncoder)
    monkeypatch.setattr(
        ask_page, "connection_settings_from_environment", lambda schema: SETTINGS
    )
    return folder


def test_another_database_prepares_again(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path
) -> None:
    flow = fake_flow(monkeypatch, answer_of(ANSWERED, PLAIN))
    page = ask(open_page(), "customers")
    other = ConnectionSettings(
        host="10.0.0.2", port=5433, database="other", schema_name="shop"
    )
    monkeypatch.setattr(
        ask_page, "connection_settings_from_environment", lambda schema: other
    )
    ask(page, "customers")
    assert len(flow.prepared) == 2


def test_a_changed_annotations_file_prepares_again(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path, tmp_path: Path
) -> None:
    flow = fake_flow(monkeypatch, answer_of(ANSWERED, PLAIN))
    annotations = tmp_path / "a.json"
    annotations.write_text("{}")
    page = ask(open_page(), "customers", annotations=str(annotations))
    page = ask(page, "customers", annotations=str(annotations))
    assert len(flow.prepared) == 1
    stamp = annotations.stat().st_mtime_ns
    os.utime(annotations, ns=(stamp + 10**9, stamp + 10**9))
    ask(page, "customers", annotations=str(annotations))
    assert len(flow.prepared) == 2


def test_cache_key_names_the_database_without_credentials() -> None:
    settings = ConnectionSettings(
        host="h", port=1, database="d", schema_name="s", username="u1", password="p1"
    )
    inputs = ask_page.AskInputs("s", "missing.json", "", None, 0.3, "q")
    key = ask_page.cache_key(inputs, settings)
    assert key[0] == "h:1/d" and key[3] is None
    assert not any(
        "u1" in str(part) or "p1" in str(part) for part in key
    ), "credentials in the cache key"


def test_a_default_work_folder_that_cannot_be_made_is_an_error(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path
) -> None:
    fake_flow(monkeypatch, answer_of(ANSWERED, PLAIN))
    work_folder.write_text("a file, not a folder")
    page = ask(open_page(), "customers")
    assert page.error[0].value.startswith("cannot create work folder")
    assert not page.exception and not page.table


def test_work_folder_of_wraps_os_errors(work_folder: Path) -> None:
    work_folder.write_text("a file, not a folder")
    with pytest.raises(ProcessingError, match="cannot create work folder"):
        ask_page.work_folder_of("")


def test_match_row_notes_a_candidate_with_slots() -> None:
    row = ask_results.match_row(Match(WITH_SLOT, -0.25, 3))
    assert row["Note"] == "needs runtime operators (M5)"
    assert row["Rank"] == 3 and row["Score"] == "-0.250"
