"""Save and load the candidates of one schema as versioned JSON Lines.

Format (version 1): the first line is a header, then one candidate per line::

    {"format_version": 1, "builder_version": 2, "schema_name": "joins_shop",
     "caps": {"max_tables": 5, "max_attrs": 2, "max_groupby": 2,
              "max_aggs": 2, "max_candidates": 1000000},
     "graph_hash": "sha256:...", "candidate_count": 2}
    {"candidate_id": "...", "sentence": "...", "sql_template": "...",
     "slots": [], "tree_key": "...", "shape_id": "", "output_columns": [...]}
    ...

graph_hash is the SHA-256 of the annotated graph (tables, columns, edges,
table types, verbs, role names, column roles), so a file built before an
annotation changed is refused as stale on load. builder_version is bumped
whenever the builder's SQL or output columns change for the same graph
(2: zero-filled LEFT counts, ANT-85), so older files are stale too; a file
without it counts as version 1. Loading also checks the
format version, the schema name, the caps, the candidate count (a cut-off
file is refused) and rebuilds each line as a Candidate, whose own checks
apply. The same candidates always give the same text.
"""

import hashlib
import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any, NamedTuple

from brutal_sql.candidates.candidate_count import Caps
from brutal_sql.candidates.model import Candidate, CandidateError
from brutal_sql.graph import Graph, graph_to_dict

CANDIDATE_FORMAT_VERSION = 1
CANDIDATE_BUILDER_VERSION = 2
HEADER_KEYS = frozenset(
    (
        "format_version",
        "builder_version",
        "schema_name",
        "caps",
        "graph_hash",
        "candidate_count",
    )
)
CANDIDATE_KEYS = (
    "candidate_id",
    "sentence",
    "sql_template",
    "slots",
    "tree_key",
    "shape_id",
    "output_columns",
)
LIST_KEYS = frozenset(("slots", "output_columns"))


class CandidateStoreError(CandidateError):
    """Raised when a candidate file cannot be written or read back."""


class StaleCandidatesError(CandidateStoreError):
    """Raised when a candidate file was built from another graph or annotations."""


class StoredCandidates(NamedTuple):
    """The candidates read from a file, with the caps they were built with."""

    caps: Caps
    candidates: list[Candidate]


def graph_hash(graph: Graph) -> str:
    """Return "sha256:<hex>" of the annotated graph; any annotation changes it.

    Raises CandidateStoreError if graph is not a Graph.
    """
    if not isinstance(graph, Graph):
        raise CandidateStoreError(f"not a Graph: {graph!r}")
    text = json.dumps(graph_to_dict(graph), sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def candidates_to_jsonl(
    candidates: Iterable[Candidate], graph: Graph, caps: Caps
) -> str:
    """Return the header line and one line per candidate, ending in a newline.

    Raises CandidateStoreError if graph is not a Graph, caps are not Caps of
    integers, or an item is not a Candidate.
    """
    hash_text = graph_hash(graph)
    records = [_candidate_to_dict(candidate) for candidate in candidates]
    header = {
        "format_version": CANDIDATE_FORMAT_VERSION,
        "builder_version": CANDIDATE_BUILDER_VERSION,
        "schema_name": graph.schema_name,
        "caps": _caps_to_dict(caps),
        "graph_hash": hash_text,
        "candidate_count": len(records),
    }
    lines = [header, *records]
    return "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)


def save_candidates(
    path: Path, candidates: Iterable[Candidate], graph: Graph, caps: Caps
) -> None:
    """Write candidates_to_jsonl output to path as UTF-8 text.

    The text goes to path.tmp first and is then renamed over path, so a crash
    never leaves a half-written file. Raises CandidateStoreError for bad
    input (see candidates_to_jsonl) or if the file cannot be written.
    """
    text = candidates_to_jsonl(candidates, graph, caps)
    temporary = Path(path).with_name(Path(path).name + ".tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    except OSError as error:
        raise CandidateStoreError(f"cannot write candidates to {path}") from error


def load_candidates(path: Path, graph: Graph) -> StoredCandidates:
    """Read a file written by save_candidates, checked against graph.

    Raises CandidateStoreError if the file cannot be read or is not a valid
    candidate file (see candidates_from_jsonl), and StaleCandidatesError if it
    was built from another graph or other annotations.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise CandidateStoreError(f"cannot read candidates from {path}") from error
    return candidates_from_jsonl(text, graph)


def candidates_from_jsonl(text: str, graph: Graph) -> StoredCandidates:
    """Rebuild the caps and candidates from candidates_to_jsonl output.

    Raises CandidateStoreError for text that is not a string, invalid JSON, a
    missing or unknown format version, another schema, bad caps, a malformed
    or invalid candidate line, a repeated candidate id, or a candidate count
    that differs from the header's; StaleCandidatesError if the graph hash
    differs from graph's (rebuild the candidates).
    """
    if not isinstance(text, str):
        raise CandidateStoreError(f"candidate text must be a string, got {type(text)}")
    lines = _split_lines(text)
    if not lines:
        raise CandidateStoreError("candidate file is empty; it needs a header line")
    header = _parse_line(lines[0], 1)
    _check_header(header, graph)
    caps = _caps_from_dict(header["caps"])
    candidates = [
        _candidate_from_dict(_parse_line(line, number), number)
        for number, line in enumerate(lines[1:], start=2)
    ]
    _check_count(candidates, header["candidate_count"])
    return StoredCandidates(caps, candidates)


def _split_lines(text: str) -> list[str]:
    """Split text at "\n" only, dropping the empty piece after a final newline.

    str.splitlines also breaks at U+2028, U+2029 and U+0085, which json.dumps
    with ensure_ascii=False leaves unescaped inside a string, so a sentence or
    SQL holding one of them would be cut in two.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _candidate_to_dict(candidate: object) -> dict[str, Any]:
    """Return one candidate as a plain dict, its tuples as lists."""
    if not isinstance(candidate, Candidate):
        raise CandidateStoreError(f"not a Candidate: {candidate!r}")
    record = {key: getattr(candidate, key) for key in CANDIDATE_KEYS}
    for key in LIST_KEYS:
        record[key] = list(record[key])
    return record


def _caps_to_dict(caps: object) -> dict[str, int]:
    """Return caps as a dict of integers, else raise CandidateStoreError."""
    if not isinstance(caps, Caps):
        raise CandidateStoreError(f"not Caps: {caps!r}")
    values = caps._asdict()
    _require_integers(values)
    return values


def _caps_from_dict(values: object) -> Caps:
    """Rebuild Caps from the header's dict of exactly the five cap integers."""
    if not isinstance(values, dict) or set(values) != set(Caps._fields):
        raise CandidateStoreError(
            f"caps must name exactly {list(Caps._fields)}, got {values!r}"
        )
    _require_integers(values)
    return Caps(**values)


def _require_integers(values: dict[str, object]) -> None:
    """Raise CandidateStoreError unless every value is an int (not a bool)."""
    for name, value in values.items():
        if not isinstance(value, int) or isinstance(value, bool):
            raise CandidateStoreError(f"cap {name} must be an integer, got {value!r}")


def _parse_line(line: str, number: int) -> dict[str, Any]:
    """Parse one line as a JSON object, naming the line number on error."""
    try:
        data = json.loads(line)
    except json.JSONDecodeError as error:
        raise CandidateStoreError(f"line {number} is not valid JSON") from error
    if not isinstance(data, dict):
        raise CandidateStoreError(f"line {number} must be a JSON object")
    return data


def _check_header(header: dict[str, Any], graph: Graph) -> None:
    """Check the header's version, keys, schema name and graph hash."""
    if not isinstance(graph, Graph):
        raise CandidateStoreError(f"not a Graph: {graph!r}")
    _check_version(header.get("format_version"))
    _check_builder_version(header.get("builder_version", 1))
    if set(header) != HEADER_KEYS:
        raise CandidateStoreError(
            f"header must have exactly {sorted(HEADER_KEYS)}, got {sorted(header)}"
        )
    if header["schema_name"] != graph.schema_name:
        raise CandidateStoreError(
            f"candidates are for schema {header['schema_name']!r}, "
            f"not {graph.schema_name!r}; rebuild the candidates for this schema"
        )
    if header["graph_hash"] != graph_hash(graph):
        raise StaleCandidatesError(
            f"stale candidate file: it was built from another version of schema "
            f"{graph.schema_name!r} or its annotations; rebuild the candidates"
        )


def _check_version(version: object) -> None:
    """Raise CandidateStoreError unless version is the int this module writes."""
    if type(version) is not int or version != CANDIDATE_FORMAT_VERSION:
        raise CandidateStoreError(
            f"unsupported candidate format {version!r}; "
            f"expected {CANDIDATE_FORMAT_VERSION}"
        )


def _check_builder_version(version: object) -> None:
    """Raise StaleCandidatesError unless version is the builder's current one."""
    if version != CANDIDATE_BUILDER_VERSION or type(version) is not int:
        raise StaleCandidatesError(
            f"stale candidate file: it was built by candidate builder version "
            f"{version!r}, not {CANDIDATE_BUILDER_VERSION}; rebuild the candidates"
        )


def _candidate_from_dict(record: dict[str, Any], number: int) -> Candidate:
    """Rebuild one candidate; Candidate checks its fields."""
    if set(record) != set(CANDIDATE_KEYS):
        raise CandidateStoreError(
            f"line {number} must have exactly {list(CANDIDATE_KEYS)}, "
            f"got {sorted(record)}"
        )
    values = dict(record)
    for key in LIST_KEYS:
        if not isinstance(values[key], list):
            raise CandidateStoreError(f"line {number}: {key} must be a list")
        values[key] = tuple(values[key])
    try:
        return Candidate(**values)
    except CandidateError as error:
        raise CandidateStoreError(f"line {number}: {error}") from error


def _check_count(candidates: list[Candidate], expected: object) -> None:
    """Check the header's count against the lines read, and that ids are unique."""
    if type(expected) is not int or expected != len(candidates):
        raise CandidateStoreError(
            f"header says {expected!r} candidates, file has {len(candidates)}; "
            "the file is cut off or edited, rebuild the candidates"
        )
    seen: set[str] = set()
    for candidate in candidates:
        if candidate.candidate_id in seen:
            raise CandidateStoreError(
                f"candidate id {candidate.candidate_id!r} is repeated"
            )
        seen.add(candidate.candidate_id)
