"""Tests for saving and loading candidates as JSON Lines (ANT-71)."""

import json
from pathlib import Path

import pytest

from brutal_sql.candidates import (
    CANDIDATE_FORMAT_VERSION,
    Candidate,
    CandidateError,
    CandidateStoreError,
    Caps,
    StaleCandidatesError,
    StoredCandidates,
    build_candidates,
    candidates_from_jsonl,
    candidates_to_jsonl,
    graph_hash,
    load_candidates,
    save_candidates,
)
from brutal_sql.candidates.test_builder import make_graph
from brutal_sql.graph import Graph
from brutal_sql.graph.annotation_apply import apply_annotations
from brutal_sql.graph.annotations import draft_annotations

GRAPH = make_graph()
CAPS = Caps(2, 1, 1, 1, 1000)
CANDIDATES = build_candidates(GRAPH, *CAPS)
TEXT = candidates_to_jsonl(CANDIDATES, GRAPH, CAPS)


def lines_of(text: str) -> list[dict]:
    return [json.loads(line) for line in text.splitlines()]


def text_of(lines: list[dict]) -> str:
    return "".join(json.dumps(line) + "\n" for line in lines)


def with_header(**changes: object) -> str:
    lines = lines_of(TEXT)
    lines[0].update(changes)
    return text_of(lines)


def with_record(index: int, **changes: object) -> str:
    lines = lines_of(TEXT)
    lines[index].update(changes)
    return text_of(lines)


def test_round_trip_text_gives_equal_records_and_caps() -> None:
    assert len(CANDIDATES) > 5 and any(c.is_aggregation for c in CANDIDATES)
    stored = candidates_from_jsonl(TEXT, GRAPH)
    assert stored == StoredCandidates(CAPS, CANDIDATES)
    assert all(isinstance(c.slots, tuple) for c in stored.candidates)


def test_round_trip_file_gives_equal_records(tmp_path: Path) -> None:
    path = tmp_path / "shop.candidates.jsonl"
    save_candidates(path, CANDIDATES, GRAPH, CAPS)
    assert load_candidates(path, GRAPH) == StoredCandidates(CAPS, CANDIDATES)


def test_file_is_one_header_line_then_one_line_per_candidate() -> None:
    lines = lines_of(TEXT)
    assert TEXT.endswith("\n")
    assert len(lines) == len(CANDIDATES) + 1
    assert lines[0]["format_version"] == CANDIDATE_FORMAT_VERSION
    assert lines[0]["schema_name"] == "shop"
    assert lines[0]["caps"]["max_tables"] == 2
    assert lines[0]["candidate_count"] == len(CANDIDATES)
    assert lines[1]["candidate_id"] == CANDIDATES[0].candidate_id


def test_same_input_gives_same_text() -> None:
    assert candidates_to_jsonl(CANDIDATES, make_graph(), CAPS) == TEXT


def test_empty_universe_round_trips() -> None:
    text = candidates_to_jsonl([], GRAPH, CAPS)
    assert candidates_from_jsonl(text, GRAPH) == StoredCandidates(CAPS, [])


def test_graph_hash_is_stable_and_marked() -> None:
    assert graph_hash(GRAPH) == graph_hash(make_graph())
    assert graph_hash(GRAPH).startswith("sha256:")


def test_changed_verb_makes_file_stale() -> None:
    with pytest.raises(StaleCandidatesError, match="stale.*rebuild"):
        candidates_from_jsonl(TEXT, make_graph(verb="ordered"))


def test_changed_table_type_makes_file_stale() -> None:
    annotations = draft_annotations(GRAPH)
    annotations["tables"]["customer"]["type"] = "dimension"
    changed = apply_annotations(GRAPH, annotations)
    with pytest.raises(StaleCandidatesError, match="stale"):
        candidates_from_jsonl(TEXT, changed)


def test_stale_error_is_a_store_and_candidate_error() -> None:
    assert issubclass(StaleCandidatesError, CandidateStoreError)
    assert issubclass(CandidateStoreError, CandidateError)


@pytest.mark.parametrize("version", [2, 0, "1", 1.0, True, None])
def test_unknown_version_raises(version: object) -> None:
    with pytest.raises(CandidateStoreError, match="unsupported candidate format"):
        candidates_from_jsonl(with_header(format_version=version), GRAPH)


def test_missing_version_raises() -> None:
    lines = lines_of(TEXT)
    del lines[0]["format_version"]
    with pytest.raises(CandidateStoreError, match="unsupported candidate format"):
        candidates_from_jsonl(text_of(lines), GRAPH)


def test_other_schema_raises() -> None:
    with pytest.raises(CandidateStoreError, match="schema 'billing'"):
        candidates_from_jsonl(with_header(schema_name="billing"), GRAPH)


def test_extra_or_missing_header_key_raises() -> None:
    with pytest.raises(CandidateStoreError, match="header must have"):
        candidates_from_jsonl(with_header(note="x"), GRAPH)
    lines = lines_of(TEXT)
    del lines[0]["caps"]
    with pytest.raises(CandidateStoreError, match="header must have"):
        candidates_from_jsonl(text_of(lines), GRAPH)


@pytest.mark.parametrize(
    "caps",
    [
        {"max_tables": 2},
        {**CAPS._asdict(), "max_tables": "2"},
        {**CAPS._asdict(), "max_aggs": True},
        [2, 1, 1, 1, 1000],
    ],
)
def test_bad_caps_in_header_raise(caps: object) -> None:
    with pytest.raises(CandidateStoreError, match="caps|cap "):
        candidates_from_jsonl(with_header(caps=caps), GRAPH)


@pytest.mark.parametrize("count", [0, 999, "7", None])
def test_count_that_differs_from_lines_raises(count: object) -> None:
    with pytest.raises(CandidateStoreError, match="cut off"):
        candidates_from_jsonl(with_header(candidate_count=count), GRAPH)


def test_cut_off_file_raises() -> None:
    cut = "".join(TEXT.splitlines(keepends=True)[:-1])
    with pytest.raises(CandidateStoreError, match="cut off"):
        candidates_from_jsonl(cut, GRAPH)


@pytest.mark.parametrize("text", ["", "not json\n", "[1, 2]\n"])
def test_bad_header_line_raises(text: str) -> None:
    with pytest.raises(CandidateStoreError, match="empty|line 1"):
        candidates_from_jsonl(text, GRAPH)


def test_bad_candidate_line_raises() -> None:
    lines = TEXT.splitlines(keepends=True)
    lines[2] = "{oops\n"
    with pytest.raises(CandidateStoreError, match="line 3 is not valid JSON"):
        candidates_from_jsonl("".join(lines), GRAPH)


def test_candidate_line_with_extra_or_missing_key_raises() -> None:
    with pytest.raises(CandidateStoreError, match="line 2 must have exactly"):
        candidates_from_jsonl(with_record(1, extra=1), GRAPH)
    lines = lines_of(TEXT)
    del lines[1]["sentence"]
    with pytest.raises(CandidateStoreError, match="line 2 must have exactly"):
        candidates_from_jsonl(text_of(lines), GRAPH)


@pytest.mark.parametrize(
    "changes",
    [
        {"sentence": ""},
        {"candidate_id": 7},
        {"slots": ["agg1"]},
        {"output_columns": []},
        {"slots": "agg1"},
    ],
)
def test_invalid_candidate_record_raises(changes: dict) -> None:
    with pytest.raises(CandidateStoreError, match="line 2"):
        candidates_from_jsonl(with_record(1, **changes), GRAPH)


def test_repeated_candidate_id_raises() -> None:
    lines = lines_of(TEXT)
    lines[2] = dict(lines[1])
    with pytest.raises(CandidateStoreError, match="repeated"):
        candidates_from_jsonl(text_of(lines), GRAPH)


def test_loading_non_text_or_non_graph_raises() -> None:
    with pytest.raises(CandidateStoreError, match="must be a string"):
        candidates_from_jsonl(TEXT.encode(), GRAPH)  # type: ignore[arg-type]
    with pytest.raises(CandidateStoreError, match="not a Graph"):
        candidates_from_jsonl(TEXT, "shop")  # type: ignore[arg-type]


def test_saving_bad_input_raises() -> None:
    with pytest.raises(CandidateStoreError, match="not a Candidate"):
        candidates_to_jsonl(["x"], GRAPH, CAPS)  # type: ignore[list-item]
    with pytest.raises(CandidateStoreError, match="not a Graph"):
        candidates_to_jsonl(CANDIDATES, None, CAPS)  # type: ignore[arg-type]
    with pytest.raises(CandidateStoreError, match="not Caps"):
        candidates_to_jsonl(CANDIDATES, GRAPH, (2, 1, 1, 1, 9))  # type: ignore
    with pytest.raises(CandidateStoreError, match="cap max_tables"):
        candidates_to_jsonl(CANDIDATES, GRAPH, Caps("2", 1, 1, 1, 9))  # type: ignore


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(CandidateStoreError, match="cannot read"):
        load_candidates(tmp_path / "missing.jsonl", GRAPH)


def test_unwritable_path_raises(tmp_path: Path) -> None:
    with pytest.raises(CandidateStoreError, match="cannot write"):
        save_candidates(tmp_path / "no" / "dir.jsonl", CANDIDATES, GRAPH, CAPS)


def test_unicode_sentence_round_trips(tmp_path: Path) -> None:
    candidate = Candidate("c/v0/r:c", "Café orders.", "SELECT 1", (), "c", "", ("a",))
    path = tmp_path / "unicode.jsonl"
    save_candidates(path, [candidate], GRAPH, CAPS)
    assert load_candidates(path, GRAPH).candidates == [candidate]


def test_graph_hash_of_non_graph_raises() -> None:
    with pytest.raises(CandidateStoreError, match="not a Graph"):
        graph_hash(Graph)  # type: ignore[arg-type]


@pytest.mark.parametrize("separator", [" ", " ", "\x85"])
def test_unicode_line_separator_in_sentence_round_trips(separator: str) -> None:
    sentence = f"Orders{separator}by date."
    candidate = Candidate("c/v0/r:c", sentence, "SELECT 1", (), "c", "", ("a",))
    text = candidates_to_jsonl([candidate], GRAPH, CAPS)
    assert candidates_from_jsonl(text, GRAPH).candidates == [candidate]


@pytest.mark.parametrize("separator", [" ", " ", "\x85"])
def test_unicode_line_separator_in_sql_round_trips(
    separator: str, tmp_path: Path
) -> None:
    sql = f'SELECT "odd{separator}name" FROM t'
    candidate = Candidate("c/v0/r:c", "Orders.", sql, (), "c", "", ("a",))
    path = tmp_path / "separator.jsonl"
    save_candidates(path, [candidate, *CANDIDATES], GRAPH, CAPS)
    stored = load_candidates(path, GRAPH)
    assert stored.candidates == [candidate, *CANDIDATES]


def test_blank_line_between_candidates_raises() -> None:
    lines = TEXT.split("\n")
    lines.insert(2, "")
    with pytest.raises(CandidateStoreError, match="line 3 is not valid JSON"):
        candidates_from_jsonl("\n".join(lines), GRAPH)
