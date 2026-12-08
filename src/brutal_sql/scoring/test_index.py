"""Tests for building and loading an embedding index with a fake encoder (ANT-73).

No model is loaded and no database is needed: the graph is the small shop
graph of the candidate tests and the encoder hashes each sentence.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from brutal_sql.candidates import Candidate, Caps, build_candidates, save_candidates
from brutal_sql.candidates.test_builder import make_graph
from brutal_sql.graph import Graph
from brutal_sql.scoring import (
    INDEX_FORMAT_VERSION,
    EmbeddingCache,
    EmbeddingIndex,
    EmbeddingIndexError,
    StaleIndexError,
    build_index,
    load_index,
    normalize_rows,
    vectors_path,
)
from brutal_sql.scoring.test_embedder import FakeEncoder, fake_vector

GRAPH = make_graph()
CAPS = Caps(2, 1, 1, 1, 1000)
CANDIDATES = build_candidates(GRAPH, *CAPS)


def save(
    folder: Path,
    candidates: list[Candidate] = CANDIDATES,
    graph: Graph = GRAPH,
    caps: Caps = CAPS,
) -> Path:
    path = folder / "shop.candidates.jsonl"
    save_candidates(path, candidates, graph, caps)
    return path


def built(folder: Path, encoder: FakeEncoder | None = None) -> tuple[Path, Path]:
    candidates_file = save(folder)
    index_file = build_index(
        candidates_file, GRAPH, encoder or FakeEncoder(), folder / "shop.index.json"
    )
    return candidates_file, index_file


def plain(candidate_id: str, sentence: str) -> Candidate:
    return Candidate(
        candidate_id, sentence, "SELECT customer.id FROM customer", (),
        "customer", "", ("customer.id",),
    )  # fmt: skip


def expected_vectors(candidates: list[Candidate]) -> np.ndarray:
    return normalize_rows(np.array([fake_vector(c.sentence) for c in candidates]))


def edit_sidecar(index_file: Path, **changes: object) -> None:
    sidecar = json.loads(index_file.read_text())
    sidecar.update(changes)
    index_file.write_text(json.dumps(sidecar))


def test_build_and_load_gives_one_row_per_candidate_in_file_order(
    tmp_path: Path,
) -> None:
    candidates_file, index_file = built(tmp_path)
    index = load_index(index_file, candidates_file, FakeEncoder())
    assert isinstance(index, EmbeddingIndex)
    assert index.candidate_ids == tuple(c.candidate_id for c in CANDIDATES)
    assert index.vectors.shape == (len(CANDIDATES), 8)
    assert index.vectors.dtype == np.float32
    assert np.allclose(index.vectors, expected_vectors(CANDIDATES), atol=1e-6)
    assert index.model_name == "fake-8"


def test_index_is_a_json_sidecar_and_an_npy_matrix(tmp_path: Path) -> None:
    _, index_file = built(tmp_path)
    sidecar = json.loads(index_file.read_text())
    assert sidecar["format_version"] == INDEX_FORMAT_VERSION
    assert sidecar["dimension"] == 8
    assert sidecar["candidates_sha256"].startswith("sha256:")
    assert vectors_path(index_file) == tmp_path / "shop.index.npy"
    assert vectors_path(index_file).is_file()


def test_loaded_vectors_are_read_only_unit_rows(tmp_path: Path) -> None:
    index = load_index(*reversed(built(tmp_path)), FakeEncoder())
    assert not index.vectors.flags.writeable
    assert np.allclose(np.linalg.norm(index.vectors, axis=1), 1.0, atol=1e-6)


def test_candidates_with_the_same_sentence_share_one_embedding(
    tmp_path: Path,
) -> None:
    candidates = [plain("a", "customers"), plain("b", "orders"), plain("c", "orders")]
    encoder = FakeEncoder()
    index_file = build_index(
        save(tmp_path, candidates), GRAPH, encoder, tmp_path / "x.json"
    )
    assert encoder.encoded_count == 2
    vectors = load_index(
        index_file, tmp_path / "shop.candidates.jsonl", FakeEncoder()
    ).vectors
    assert np.array_equal(vectors[1], vectors[2])


def test_rebuild_with_same_cache_embeds_nothing_new(tmp_path: Path) -> None:
    encoder, cache = FakeEncoder(), EmbeddingCache()
    candidates_file = save(tmp_path)
    first = load_index(
        build_index(candidates_file, GRAPH, encoder, tmp_path / "a.json", cache),
        candidates_file,
        FakeEncoder(),
    )
    calls = len(encoder.calls)
    second = load_index(
        build_index(candidates_file, GRAPH, encoder, tmp_path / "b.json", cache),
        candidates_file,
        FakeEncoder(),
    )
    assert len(encoder.calls) == calls
    assert np.array_equal(first.vectors, second.vectors)


def test_rebuild_with_one_new_candidate_embeds_only_its_sentence(
    tmp_path: Path,
) -> None:
    encoder, cache = FakeEncoder(), EmbeddingCache()
    old = [plain("a", "customers"), plain("b", "orders")]
    build_index(save(tmp_path, old), GRAPH, encoder, tmp_path / "i.json", cache)
    new = [*old, plain("c", "customers who placed orders")]
    build_index(save(tmp_path, new), GRAPH, encoder, tmp_path / "i.json", cache)
    assert encoder.calls[-1] == ["customers who placed orders"]
    assert load_index(
        tmp_path / "i.json", tmp_path / "shop.candidates.jsonl", FakeEncoder()
    )


def test_identical_rebuild_of_candidates_keeps_the_index_valid(
    tmp_path: Path,
) -> None:
    candidates_file, index_file = built(tmp_path)
    save(tmp_path, build_candidates(make_graph(), *CAPS))
    assert len(load_index(index_file, candidates_file, FakeEncoder()).candidate_ids) > 5


@pytest.mark.parametrize(
    "graph, caps",
    [(make_graph("ordered"), CAPS), (GRAPH, Caps(2, 1, 0, 0, 1000))],
    ids=["changed verb", "changed caps"],
)
def test_index_is_stale_after_candidates_rebuilt(
    tmp_path: Path, graph: Graph, caps: Caps
) -> None:
    candidates_file, index_file = built(tmp_path)
    save(tmp_path, build_candidates(graph, *caps), graph, caps)
    with pytest.raises(StaleIndexError, match="rebuild the index"):
        load_index(index_file, candidates_file, FakeEncoder())


def test_index_is_stale_after_one_candidate_line_changes(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    text = candidates_file.read_text()
    candidates_file.write_text(text.replace(CANDIDATES[0].sentence, "renamed", 1))
    with pytest.raises(StaleIndexError):
        load_index(index_file, candidates_file, FakeEncoder())


def test_load_with_the_same_model_returns_its_name(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    assert load_index(index_file, candidates_file, FakeEncoder()).model_name == (
        "fake-8"
    )


def test_load_refuses_an_encoder_of_another_model(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    with pytest.raises(EmbeddingIndexError, match="built with 'fake-8', not 'other'"):
        load_index(index_file, candidates_file, FakeEncoder("other"))


def test_load_refuses_something_that_is_not_an_encoder(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    with pytest.raises(EmbeddingIndexError, match="not a SentenceEncoder"):
        load_index(index_file, candidates_file, "fake-8")  # type: ignore
