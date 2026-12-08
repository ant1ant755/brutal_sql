"""Negative tests for building and loading an embedding index (ANT-73)."""

import json
from pathlib import Path

import numpy as np
import pytest

from brutal_sql.candidates import StaleCandidatesError
from brutal_sql.candidates.test_builder import make_graph
from brutal_sql.scoring import (
    EmbeddingError,
    EmbeddingIndexError,
    StaleIndexError,
    build_index,
    load_index,
    vectors_path,
)
from brutal_sql.scoring.index_store import sha256_of
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.scoring.test_index import GRAPH, built, edit_sidecar, save


class PicklePayload:
    """Unpickling it would write a marker file, so a test can see code ran."""

    def __init__(self, marker: Path) -> None:
        self.marker = marker

    def __reduce__(self) -> tuple:
        return (Path.write_text, (self.marker, "ran"))


def rewrite_vectors(
    index_file: Path, matrix: np.ndarray, allow_pickle: bool = False
) -> None:
    """Replace the .npy and record its new hash, to reach the checks after it."""
    np.save(vectors_path(index_file), matrix, allow_pickle=allow_pickle)
    data = vectors_path(index_file).read_bytes()
    edit_sidecar(index_file, vectors_sha256=sha256_of(data))


def test_build_refuses_an_index_file_not_ending_in_json(tmp_path: Path) -> None:
    with pytest.raises(EmbeddingIndexError, match=r"\.json"):
        build_index(save(tmp_path), GRAPH, FakeEncoder(), tmp_path / "x.npy")


def test_build_refuses_a_missing_candidates_file(tmp_path: Path) -> None:
    with pytest.raises(EmbeddingIndexError, match="cannot read"):
        build_index(tmp_path / "none.jsonl", GRAPH, FakeEncoder(), tmp_path / "x.json")


def test_build_refuses_stale_candidates(tmp_path: Path) -> None:
    candidates_file = save(tmp_path)
    with pytest.raises(EmbeddingIndexError, match="cannot index") as raised:
        build_index(
            candidates_file, make_graph("ordered"), FakeEncoder(), tmp_path / "x.json"
        )
    assert isinstance(raised.value.__cause__, StaleCandidatesError)


def test_build_refuses_a_file_with_no_candidates(tmp_path: Path) -> None:
    with pytest.raises(EmbeddingIndexError, match="no candidates"):
        build_index(save(tmp_path, []), GRAPH, FakeEncoder(), tmp_path / "x.json")


def test_build_refuses_text_that_is_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(EmbeddingIndexError, match="UTF-8"):
        build_index(path, GRAPH, FakeEncoder(), tmp_path / "x.json")


def test_build_refuses_a_bad_encoder(tmp_path: Path) -> None:
    with pytest.raises(EmbeddingError, match="SentenceEncoder"):
        build_index(save(tmp_path), GRAPH, object(), tmp_path / "x.json")


def test_build_refuses_a_path_that_is_not_a_path(tmp_path: Path) -> None:
    with pytest.raises(EmbeddingIndexError, match="not a file path"):
        build_index(42, GRAPH, FakeEncoder(), tmp_path / "x.json")  # type: ignore


def test_load_refuses_a_missing_index_or_vectors_file(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    with pytest.raises(EmbeddingIndexError, match="cannot read index"):
        load_index(tmp_path / "none.json", candidates_file, FakeEncoder())
    vectors_path(index_file).unlink()
    with pytest.raises(EmbeddingIndexError, match="cannot read vectors"):
        load_index(index_file, candidates_file, FakeEncoder())


def test_load_refuses_a_missing_candidates_file(tmp_path: Path) -> None:
    _, index_file = built(tmp_path)
    with pytest.raises(EmbeddingIndexError, match="cannot read"):
        load_index(index_file, tmp_path / "none.jsonl", FakeEncoder())


def test_load_refuses_a_sidecar_that_is_not_a_json_object(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    index_file.write_text("[1, 2]")
    with pytest.raises(EmbeddingIndexError, match="JSON object"):
        load_index(index_file, candidates_file, FakeEncoder())
    index_file.write_text("{not json")
    with pytest.raises(EmbeddingIndexError, match="not valid JSON"):
        load_index(index_file, candidates_file, FakeEncoder())


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"format_version": 2}, "unsupported index format"),
        ({"format_version": True}, "unsupported index format"),
        ({"extra": 1}, "exactly"),
        ({"model_name": " "}, "model_name"),
        ({"graph_hash": "md5:x"}, "graph_hash"),
        ({"dimension": 0}, "dimension"),
        ({"candidate_ids": []}, "non-empty list"),
        ({"candidate_ids": ["a", "a"]}, "repeat"),
        ({"candidate_ids": ["a", 3]}, "candidate id"),
    ],
)
def test_load_refuses_a_bad_sidecar(
    tmp_path: Path, changes: dict, message: str
) -> None:
    candidates_file, index_file = built(tmp_path)
    edit_sidecar(index_file, **changes)
    with pytest.raises(EmbeddingIndexError, match=message):
        load_index(index_file, candidates_file, FakeEncoder())


def test_load_refuses_a_sidecar_with_another_candidates_hash(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    edit_sidecar(index_file, candidates_sha256="sha256:0")
    with pytest.raises(StaleIndexError):
        load_index(index_file, candidates_file, FakeEncoder())


def test_load_refuses_ids_that_do_not_match_the_rows(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    ids = json.loads(index_file.read_text())["candidate_ids"]
    edit_sidecar(index_file, candidate_ids=ids[:-1])
    with pytest.raises(EmbeddingIndexError, match="one row per candidate id"):
        load_index(index_file, candidates_file, FakeEncoder())


@pytest.mark.parametrize(
    "row, message",
    [(0.0, "all zeros"), (np.nan, "NaN or infinite"), (np.inf, "NaN or infinite")],
)
def test_load_refuses_a_zero_or_non_finite_row(
    tmp_path: Path, row: float, message: str
) -> None:
    candidates_file, index_file = built(tmp_path)
    matrix = np.load(vectors_path(index_file))
    matrix[1] = row
    rewrite_vectors(index_file, matrix)
    with pytest.raises(EmbeddingIndexError, match=message):
        load_index(index_file, candidates_file, FakeEncoder())


def test_load_refuses_vectors_that_are_not_float32(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    matrix = np.load(vectors_path(index_file)).astype(np.float64)
    rewrite_vectors(index_file, matrix)
    with pytest.raises(EmbeddingIndexError, match="float32"):
        load_index(index_file, candidates_file, FakeEncoder())


def test_load_never_unpickles_the_vectors_file(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    marker = tmp_path / "unpickled.txt"
    objects = np.array([PicklePayload(marker), None], dtype=object)
    rewrite_vectors(index_file, objects, allow_pickle=True)
    with pytest.raises(EmbeddingIndexError, match="cannot read vectors"):
        load_index(index_file, candidates_file, FakeEncoder())
    assert not marker.exists(), "loading the index ran pickled code"


def test_load_refuses_vectors_from_another_build(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    matrix = np.load(vectors_path(index_file))
    np.save(vectors_path(index_file), matrix[::-1].copy())
    with pytest.raises(EmbeddingIndexError, match="do not belong to this index"):
        load_index(index_file, candidates_file, FakeEncoder())


def test_load_refuses_an_index_file_not_ending_in_json(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    with pytest.raises(EmbeddingIndexError, match=r"\.json"):
        load_index(vectors_path(index_file), candidates_file, FakeEncoder())


def test_build_leaves_no_temporary_files(tmp_path: Path) -> None:
    built(tmp_path)
    assert not list(tmp_path.glob("*.tmp"))
