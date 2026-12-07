"""Definition of done for ANT-71: the joins_shop universe saved and loaded.

Default caps are the ones ANT-61 and ANT-70 use for joins_shop: up to 5
tables, 2 attribute phrases, 2 group columns and 2 aggregates, with the
default max_candidates. Never skipped: start the database with
`docker compose up -d`.
"""

import time
from pathlib import Path

import pytest

from brutal_sql.candidates import (
    Candidate,
    Caps,
    StaleCandidatesError,
    StoredCandidates,
    build_candidates,
    load_candidates,
    save_candidates,
)
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import build_annotated_graph
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE, annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.graph.annotations import annotations_from_json

pytestmark = pytest.mark.postgres

DEFAULT_CAPS = Caps(5, 2, 2, 2, MAX_CANDIDATES)


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, *DEFAULT_CAPS)


def test_joins_shop_file_writes_and_loads_in_under_5_seconds(
    graph: Graph, candidates: list[Candidate], tmp_path: Path
) -> None:
    path = tmp_path / "joins_shop.candidates.jsonl"
    started = time.perf_counter()
    save_candidates(path, candidates, graph, DEFAULT_CAPS)
    stored = load_candidates(path, graph)
    elapsed = time.perf_counter() - started
    assert elapsed < 5, f"save + load took {elapsed:.2f} s"
    assert stored == StoredCandidates(DEFAULT_CAPS, candidates)
    assert len(stored.candidates) > 1000


def test_changed_verb_makes_joins_shop_file_stale(
    joins_shop_schema: ConnectionSettings,
    graph: Graph,
    candidates: list[Candidate],
    tmp_path: Path,
) -> None:
    path = tmp_path / "joins_shop.candidates.jsonl"
    save_candidates(path, candidates, graph, DEFAULT_CAPS)
    annotations = annotations_from_json(ANNOTATIONS_FILE.read_text())
    edge = next(iter(annotations["edges"].values()))
    edge["verb_forward"] = edge["verb_forward"] + " again"
    changed = build_annotated_graph(joins_shop_schema, annotations)
    with pytest.raises(StaleCandidatesError, match="stale.*rebuild"):
        load_candidates(path, changed)


def test_freshly_built_unchanged_graph_loads_the_file(
    joins_shop_schema: ConnectionSettings,
    graph: Graph,
    candidates: list[Candidate],
    tmp_path: Path,
) -> None:
    path = tmp_path / "joins_shop.candidates.jsonl"
    save_candidates(path, candidates, graph, DEFAULT_CAPS)
    fresh_graph = annotated_shop(joins_shop_schema)
    assert fresh_graph is not graph
    assert load_candidates(path, fresh_graph) == StoredCandidates(
        DEFAULT_CAPS, candidates
    )
