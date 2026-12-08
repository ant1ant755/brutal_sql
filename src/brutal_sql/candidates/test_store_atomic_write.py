"""save_candidates writes through a temporary file and a rename (ANT-74)."""

from pathlib import Path

import pytest

from brutal_sql.candidates import CandidateStoreError, load_candidates, save_candidates
from brutal_sql.scoring.test_index import CANDIDATES, CAPS, GRAPH


def test_save_replaces_the_file_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    path = tmp_path / "shop.candidates.jsonl"
    path.write_text("old, half-written content")
    save_candidates(path, CANDIDATES, GRAPH, CAPS)
    assert load_candidates(path, GRAPH).candidates == CANDIDATES
    assert [item.name for item in tmp_path.iterdir()] == [path.name]


def test_save_into_a_missing_folder_raises_and_writes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "missing" / "shop.candidates.jsonl"
    with pytest.raises(CandidateStoreError, match="cannot write candidates"):
        save_candidates(path, CANDIDATES, GRAPH, CAPS)
    assert list(tmp_path.iterdir()) == []
