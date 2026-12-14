"""Unit tests for the file names of a run with derived nodes (ANT-117)."""

from pathlib import Path

import pytest

from brutal_sql.candidates import Caps
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.prepared_schema import DERIVED_SUFFIX, schema_files

CAPS = Caps(4, 2, 2, 2, 1_000_000)


def test_derived_files_have_their_own_names(tmp_path: Path) -> None:
    files = schema_files(tmp_path, "joins_shop", CAPS, derived=True)
    stem = "joins_shop.c4-2-2-2-1000000" + DERIVED_SUFFIX
    assert files.candidates_file == tmp_path / f"{stem}.candidates.jsonl"
    assert files.index_file == tmp_path / f"{stem}.index.json"


def test_default_file_names_are_unchanged(tmp_path: Path) -> None:
    files = schema_files(tmp_path, "joins_shop", CAPS)
    assert files.candidates_file.name == "joins_shop.c4-2-2-2-1000000.candidates.jsonl"
    assert files == schema_files(tmp_path, "joins_shop", CAPS, derived=False)


def test_derived_files_still_check_the_schema_name(tmp_path: Path) -> None:
    with pytest.raises(ProcessingError, match="file name"):
        schema_files(tmp_path, "../x", CAPS, derived=True)
