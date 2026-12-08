"""Definition of done for ANT-73: the joins_shop embedding index.

Uses the joins_shop candidates at the default caps and the fake encoder, so
no model is downloaded. Never skipped: start the database with
`docker compose up -d`.
"""

from pathlib import Path

import numpy as np
import pytest

from brutal_sql.candidates import (
    Candidate,
    build_candidates,
    load_candidates,
    save_candidates,
)
from brutal_sql.candidates.test_store_postgres import DEFAULT_CAPS
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import build_annotated_graph
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE, annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.graph.annotations import annotations_from_json
from brutal_sql.scoring import (
    EmbeddingCache,
    StaleIndexError,
    build_index,
    load_index,
    normalize_rows,
)
from brutal_sql.scoring.test_embedder import FakeEncoder, fake_vector

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, *DEFAULT_CAPS)


def saved(folder: Path, candidates: list[Candidate], graph: Graph) -> Path:
    path = folder / "joins_shop.candidates.jsonl"
    save_candidates(path, candidates, graph, DEFAULT_CAPS)
    return path


def test_joins_shop_index_has_one_vector_per_candidate_in_id_order(
    graph: Graph, candidates: list[Candidate], tmp_path: Path
) -> None:
    candidates_file = saved(tmp_path, candidates, graph)
    encoder = FakeEncoder()
    index_file = build_index(
        candidates_file, graph, encoder, tmp_path / "joins_shop.index.json"
    )
    index = load_index(index_file, candidates_file, FakeEncoder())
    stored = load_candidates(candidates_file, graph).candidates
    assert index.candidate_ids == tuple(c.candidate_id for c in stored)
    assert index.vectors.shape == (len(stored), 8)
    expected = normalize_rows(np.array([fake_vector(c.sentence) for c in stored]))
    assert np.allclose(index.vectors, expected, atol=1e-6)
    assert encoder.encoded_count == len({c.sentence for c in stored})


def test_joins_shop_rebuild_with_unchanged_sentences_embeds_nothing_new(
    graph: Graph, candidates: list[Candidate], tmp_path: Path
) -> None:
    candidates_file = saved(tmp_path, candidates, graph)
    encoder, cache = FakeEncoder(), EmbeddingCache()
    build_index(candidates_file, graph, encoder, tmp_path / "a.json", cache)
    encoded = encoder.encoded_count
    build_index(candidates_file, graph, encoder, tmp_path / "b.json", cache)
    assert encoder.encoded_count == encoded
    assert cache.hits == len({c.sentence for c in candidates})


def test_joins_shop_index_is_stale_after_candidates_rebuilt(
    joins_shop_schema: ConnectionSettings,
    graph: Graph,
    candidates: list[Candidate],
    tmp_path: Path,
) -> None:
    candidates_file = saved(tmp_path, candidates, graph)
    index_file = build_index(candidates_file, graph, FakeEncoder(), tmp_path / "i.json")
    annotations = annotations_from_json(ANNOTATIONS_FILE.read_text())
    edge = next(iter(annotations["edges"].values()))
    edge["verb_forward"] = edge["verb_forward"] + " again"
    changed = build_annotated_graph(joins_shop_schema, annotations)
    saved(tmp_path, build_candidates(changed, *DEFAULT_CAPS), changed)
    with pytest.raises(StaleIndexError, match="rebuild the index"):
        load_index(index_file, candidates_file, FakeEncoder())
