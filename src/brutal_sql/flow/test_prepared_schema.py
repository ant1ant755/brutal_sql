"""Unit tests for prepare_schema's input checks and file names (ANT-74).

Bad input is refused before any connection is made, so these settings point
at a port where nothing listens; no database is needed.
"""

from pathlib import Path

import pytest

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.prepared_schema import DEFAULT_CAPS, prepare_schema, schema_files
from brutal_sql.scoring.test_embedder import FakeEncoder

NOWHERE = ConnectionSettings("127.0.0.1", 1, "no_database", "no_schema")
CAPS = Caps(2, 1, 0, 0, 500)


def prepare(folder: Path, settings: object = NOWHERE, caps: object = CAPS) -> None:
    prepare_schema(
        settings,  # type: ignore[arg-type]
        "shop",
        annotations_file=Path("missing.json"),
        work_folder=folder,
        caps=caps,  # type: ignore[arg-type]
        encoder=FakeEncoder(),
    )


def test_schema_files_are_named_after_the_schema_and_caps(tmp_path: Path) -> None:
    files = schema_files(tmp_path, "joins_shop", CAPS)
    assert (
        files.candidates_file == tmp_path / "joins_shop.c2-1-0-0-500.candidates.jsonl"
    )
    assert files.index_file == tmp_path / "joins_shop.c2-1-0-0-500.index.json"


def test_other_caps_get_other_files(tmp_path: Path) -> None:
    assert schema_files(tmp_path, "shop", CAPS) != schema_files(
        tmp_path, "shop", DEFAULT_CAPS
    )


@pytest.mark.parametrize("schema", ["", " ", "../shop", "a/b", ".hidden", None])
def test_schema_that_is_not_a_plain_name_is_refused(
    schema: object, tmp_path: Path
) -> None:
    with pytest.raises(ProcessingError, match="schema"):
        schema_files(tmp_path, schema, CAPS)  # type: ignore[arg-type]


@pytest.mark.parametrize("caps", [(2, 1, 0, 0, 500), Caps(2, 1, 0, 0, "500"), None])
def test_caps_that_are_not_caps_of_integers_are_refused(
    caps: object, tmp_path: Path
) -> None:
    with pytest.raises(ProcessingError, match="caps must be Caps"):
        prepare(tmp_path, caps=caps)


def test_default_caps_are_five_two_two_two() -> None:
    assert tuple(DEFAULT_CAPS)[:4] == (5, 2, 2, 2)


def test_missing_work_folder_is_refused_before_any_database_work(
    tmp_path: Path,
) -> None:
    with pytest.raises(ProcessingError, match="is not a folder"):
        prepare(tmp_path / "missing")


def test_work_folder_that_is_a_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("x")
    with pytest.raises(ProcessingError, match="is not a folder"):
        prepare(tmp_path / "file")


def test_settings_of_the_wrong_type_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ProcessingError, match="ConnectionSettings"):
        prepare(tmp_path, settings="postgresql://somewhere")
