"""The candidate build output on joins_shop (ANT-76): counts, no credentials.

Small caps keep it cheap. Never skipped: start the database with
`docker compose up -d`.
"""

import logging
from pathlib import Path

import pytest

from brutal_sql.candidates import Caps, load_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.prepared_schema import load_or_build_candidates
from brutal_sql.flow.test_golden_count_postgres import annotated_shop

pytestmark = pytest.mark.postgres

SMALL_CAPS = Caps(2, 1, 1, 1, 100_000)


def test_build_logs_zero_collisions_and_no_credentials(
    joins_shop_schema: ConnectionSettings,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = annotated_shop(joins_shop_schema)
    path = tmp_path / "joins_shop.candidates.jsonl"
    with caplog.at_level(logging.INFO, logger="brutal_sql.flow.prepared_schema"):
        candidates = load_or_build_candidates(path, graph, SMALL_CAPS)
    assert "0 duplicates dropped, 0 sentence collisions" in caplog.text
    assert f"Candidate build: {len(candidates)} candidates" in caplog.text
    assert not any(
        r.levelno >= logging.WARNING and r.name == "brutal_sql.flow.prepared_schema"
        for r in caplog.records
    )
    messages = "\n".join(record.getMessage() for record in caplog.records)
    password_logged = joins_shop_schema.password in messages
    username_logged = joins_shop_schema.username in messages
    assert not password_logged, "log shows the password"
    assert not username_logged, "log shows the username"
    assert load_candidates(path, graph).candidates == candidates
