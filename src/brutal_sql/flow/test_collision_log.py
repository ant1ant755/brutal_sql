"""Unit tests for the candidate build output of prepare_schema (ANT-76).

The build and the save are replaced, so no database is needed.
"""

import logging
from pathlib import Path

import pytest

from brutal_sql.candidates import Candidate, CandidateError, Caps
from brutal_sql.candidates.test_builder import make_graph
from brutal_sql.candidates.test_collisions import A_FROM_ORDERS, OTHER, A, B
from brutal_sql.flow import prepared_schema

CAPS = Caps(2, 1, 0, 0, 500)


def build_with(
    monkeypatch: pytest.MonkeyPatch, built: list[Candidate], tmp_path: Path
) -> tuple[list[Candidate], list[list[Candidate]]]:
    """Run load_or_build_candidates on a stubbed build; return result and saves."""
    saved: list[list[Candidate]] = []
    monkeypatch.setattr(prepared_schema, "build_candidates", lambda *_: built)
    monkeypatch.setattr(
        prepared_schema, "save_candidates", lambda _f, c, *_: saved.append(c)
    )
    result = prepared_schema.load_or_build_candidates(
        tmp_path / "shop.candidates.jsonl", make_graph(), CAPS
    )
    return result, saved


def test_duplicates_are_dropped_before_saving_and_collisions_warned(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="brutal_sql.flow.prepared_schema"):
        result, saved = build_with(monkeypatch, [A, A_FROM_ORDERS, B], tmp_path)
    assert result == [A, B] and saved == [[A, B]]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "1 duplicates dropped, 1 sentence collisions" in message
    assert A.candidate_id in message and B.candidate_id in message


def test_build_without_collisions_logs_counts_at_info(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="brutal_sql.flow.prepared_schema"):
        result, saved = build_with(monkeypatch, [A, OTHER], tmp_path)
    assert result == [A, OTHER] and saved == [[A, OTHER]]
    assert all(r.levelno == logging.INFO for r in caplog.records)
    assert "0 duplicates dropped, 0 sentence collisions" in caplog.text


def test_build_that_returns_a_non_candidate_is_refused_and_not_saved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    saved: list[object] = []
    built: list[object] = [A, "not a candidate"]
    monkeypatch.setattr(prepared_schema, "build_candidates", lambda *_: built)
    monkeypatch.setattr(prepared_schema, "save_candidates", lambda *a: saved.append(a))
    with pytest.raises(CandidateError, match="not a Candidate"):
        prepared_schema.load_or_build_candidates(
            tmp_path / "shop.candidates.jsonl", make_graph(), CAPS
        )
    assert saved == []
