"""Tests for the candidate builder version in a candidate file's header (ANT-85).

A file saved by an older candidate builder (before zero-filled LEFT counts,
or before derived AGG slots were named apart, ANT-117) must count as stale,
so load_or_build_candidates rebuilds it.
"""

import json
from pathlib import Path

import pytest

from brutal_sql.candidates import (
    CANDIDATE_BUILDER_VERSION,
    StaleCandidatesError,
    StoredCandidates,
    candidates_from_jsonl,
    save_candidates,
)
from brutal_sql.candidates.test_store import CANDIDATES, CAPS, GRAPH, TEXT
from brutal_sql.flow.prepared_schema import load_or_build_candidates


def header_changed(text: str, **changes: object) -> str:
    """Return text with its header updated; a None value removes the key."""
    lines = text.splitlines()
    header = json.loads(lines[0])
    header.update(changes)
    header = {key: value for key, value in header.items() if value is not None}
    return "\n".join([json.dumps(header), *lines[1:]]) + "\n"


def test_header_names_the_current_builder_version() -> None:
    header = json.loads(TEXT.splitlines()[0])
    assert header["builder_version"] == CANDIDATE_BUILDER_VERSION == 3
    assert candidates_from_jsonl(TEXT, GRAPH) == StoredCandidates(CAPS, CANDIDATES)


@pytest.mark.parametrize("version", [None, 1, 2, 4, "3", 3.0, True])
def test_other_builder_version_is_stale(version: object) -> None:
    with pytest.raises(StaleCandidatesError, match="builder version.*rebuild"):
        candidates_from_jsonl(header_changed(TEXT, builder_version=version), GRAPH)


def test_version_2_file_is_refused_with_a_clear_error() -> None:
    with pytest.raises(StaleCandidatesError) as raised:
        candidates_from_jsonl(header_changed(TEXT, builder_version=2), GRAPH)
    assert str(raised.value) == (
        "stale candidate file: it was built by candidate builder version 2, "
        "not 3; rebuild the candidates"
    )


def test_file_from_an_older_builder_is_rebuilt(tmp_path: Path) -> None:
    path = tmp_path / "shop.candidates.jsonl"
    save_candidates(path, CANDIDATES, GRAPH, CAPS)
    path.write_text(header_changed(path.read_text(), builder_version=None))
    rebuilt = load_or_build_candidates(path, GRAPH, CAPS)
    assert [c.candidate_id for c in rebuilt] == [c.candidate_id for c in CANDIDATES]
    assert json.loads(path.read_text().splitlines()[0])["builder_version"] == 3
