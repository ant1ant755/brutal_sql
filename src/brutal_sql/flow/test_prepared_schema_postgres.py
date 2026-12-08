"""prepare_schema on joins_shop with the fake encoder (ANT-74).

Covers reuse of the saved files, the rebuild of stale candidates and a stale
index, caps kept in separate files, and the files that are refused. Never
skipped: start the database with `docker compose up -d`.
"""

import json
import logging
from pathlib import Path

import pytest

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import answer
from brutal_sql.flow.prepared_schema import (
    PreparedSchema,
    prepare_schema,
    schema_files,
)
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.scoring import EmbeddingCache
from brutal_sql.scoring.test_embedder import FakeEncoder

pytestmark = pytest.mark.postgres

SMALL_CAPS = Caps(2, 1, 0, 0, MAX_CANDIDATES)
TINY_CAPS = Caps(1, 0, 0, 0, MAX_CANDIDATES)


def prepare(
    settings: ConnectionSettings, folder: Path, **options: object
) -> PreparedSchema:
    options = {"caps": SMALL_CAPS, "encoder": FakeEncoder(), **options}
    return prepare_schema(
        settings,
        "joins_shop",
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        **options,  # type: ignore[arg-type]
    )


def mark_stale(candidates_file: Path) -> None:
    """Change the graph hash in the header, as an older graph would have."""
    header, rest = candidates_file.read_text().split("\n", 1)
    record = json.loads(header)
    record["graph_hash"] = "sha256:" + "0" * 64
    candidates_file.write_text(json.dumps(record) + "\n" + rest)


def test_prepared_schema_answers_many_questions(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    prepared = prepare(joins_shop_schema, tmp_path)
    assert len(prepared.candidates) == len(prepared.index.candidate_ids)
    for candidate in prepared.candidates[:3]:
        top = answer(prepared, candidate.sentence, 1).matches[0]
        assert top.candidate.sentence == candidate.sentence


def test_second_prepare_reuses_the_saved_files(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    encoder, cache = FakeEncoder(), EmbeddingCache()
    first = prepare(joins_shop_schema, tmp_path, encoder=encoder, cache=cache)
    files = schema_files(tmp_path, "joins_shop", SMALL_CAPS)
    stamps = [path.stat().st_mtime_ns for path in files]
    encoded = encoder.encoded_count
    second = prepare(joins_shop_schema, tmp_path, encoder=encoder, cache=cache)
    assert second.candidates == first.candidates
    assert [path.stat().st_mtime_ns for path in files] == stamps
    assert encoder.encoded_count == encoded


def logged_messages(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


def assert_no_credentials(text: str, settings: ConnectionSettings) -> None:
    assert settings.password not in text, "log shows the password"
    assert settings.username not in text, "log shows the username"


def test_stale_candidates_are_rebuilt_with_a_warning(
    joins_shop_schema: ConnectionSettings,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    first = prepare(joins_shop_schema, tmp_path)
    files = schema_files(tmp_path, "joins_shop", SMALL_CAPS)
    mark_stale(files.candidates_file)
    with caplog.at_level(logging.WARNING, logger="brutal_sql.flow.prepared_schema"):
        again = prepare(joins_shop_schema, tmp_path)
    assert again.candidates == first.candidates
    header = json.loads(files.candidates_file.read_text().split("\n", 1)[0])
    assert header["graph_hash"] == first.index.graph_hash
    assert "Rebuilding stale candidates" in logged_messages(caplog)
    assert_no_credentials(logged_messages(caplog), joins_shop_schema)


def test_stale_index_is_rebuilt_with_a_warning(
    joins_shop_schema: ConnectionSettings,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    first = prepare(joins_shop_schema, tmp_path)
    index_file = schema_files(tmp_path, "joins_shop", SMALL_CAPS).index_file
    sidecar = json.loads(index_file.read_text())
    sidecar["candidates_sha256"] = "sha256:" + "0" * 64
    index_file.write_text(json.dumps(sidecar))
    with caplog.at_level(logging.WARNING, logger="brutal_sql.flow.prepared_schema"):
        again = prepare(joins_shop_schema, tmp_path)
    assert again.index.candidates_sha256 == first.index.candidates_sha256
    assert "Rebuilding stale index" in logged_messages(caplog)
    assert_no_credentials(logged_messages(caplog), joins_shop_schema)


def test_index_of_another_graph_is_refused(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    prepare(joins_shop_schema, tmp_path)
    index_file = schema_files(tmp_path, "joins_shop", SMALL_CAPS).index_file
    sidecar = json.loads(index_file.read_text())
    sidecar["graph_hash"] = "sha256:" + "0" * 64
    index_file.write_text(json.dumps(sidecar))
    with pytest.raises(ProcessingError, match="another graph; delete it"):
        prepare(joins_shop_schema, tmp_path)


def test_other_caps_keep_their_own_files(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    small = prepare(joins_shop_schema, tmp_path)
    tiny = prepare(joins_shop_schema, tmp_path, caps=TINY_CAPS)
    assert len(tiny.candidates) < len(small.candidates)
    for caps in (SMALL_CAPS, TINY_CAPS):
        assert all(
            path.is_file() for path in schema_files(tmp_path, "joins_shop", caps)
        )


def test_candidates_file_renamed_to_other_caps_is_refused(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    prepare(joins_shop_schema, tmp_path, caps=TINY_CAPS)
    tiny = schema_files(tmp_path, "joins_shop", TINY_CAPS).candidates_file
    tiny.rename(schema_files(tmp_path, "joins_shop", SMALL_CAPS).candidates_file)
    with pytest.raises(ProcessingError, match="holds candidates for caps"):
        prepare(joins_shop_schema, tmp_path)


def test_index_of_another_model_is_refused(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    prepare(joins_shop_schema, tmp_path)
    with pytest.raises(ProcessingError, match="joins_shop.*rebuild the index"):
        prepare(joins_shop_schema, tmp_path, encoder=FakeEncoder("fake-other"))


def test_invalid_candidates_file_is_refused_not_rebuilt(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    candidates_file = schema_files(tmp_path, "joins_shop", SMALL_CAPS).candidates_file
    candidates_file.write_text("not json\n")
    with pytest.raises(ProcessingError, match="joins_shop.*not valid JSON"):
        prepare(joins_shop_schema, tmp_path)
    assert candidates_file.read_text() == "not json\n"


def test_missing_annotations_file_raises(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    with pytest.raises(ProcessingError, match="annotations file"):
        prepare_schema(
            joins_shop_schema,
            "joins_shop",
            annotations_file=tmp_path / "missing.json",
            work_folder=tmp_path,
            encoder=FakeEncoder(),
        )
