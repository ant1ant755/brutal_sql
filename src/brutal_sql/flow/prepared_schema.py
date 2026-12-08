"""Prepare a schema for questions: its graph, candidates and embedding index.

prepare_schema does the costly work once: it builds the schema's annotated
graph, then loads its candidates and index from a work folder, building
whichever is missing or out of date. The caps are part of the file names, so
runs with other caps keep their own files in the same folder::

    <work_folder>/<schema>.c5-2-2-2-1000000.candidates.jsonl
    <work_folder>/<schema>.c5-2-2-2-1000000.index.json (+ .npy)

The candidates are rebuilt when stale (another graph or other annotations);
the index is rebuilt when its candidates file changed. An invalid file, or
an index of another model built from unchanged candidates, is refused. The
PreparedSchema can then answer many questions (see answer_question).
"""

import dataclasses
import logging
from pathlib import Path
from typing import NamedTuple

from brutal_sql.candidates import (
    Candidate,
    CandidateStoreError,
    Caps,
    StaleCandidatesError,
    build_candidates,
    check_candidates,
    describe_check,
    graph_hash,
    load_candidates,
    save_candidates,
)
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.annotated_graph import build_annotated_graph
from brutal_sql.flow.join_tree_view import read_annotations
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.graph import Graph, GraphError
from brutal_sql.scoring import (
    EmbeddingCache,
    EmbeddingError,
    EmbeddingIndex,
    MiniLMEncoder,
    SentenceEncoder,
    StaleIndexError,
    build_index,
    load_index,
)
from brutal_sql.sentences.templates import SentenceTemplateError

logger = logging.getLogger(__name__)

DEFAULT_CAPS = Caps(5, 2, 2, 2, MAX_CANDIDATES)
"""Up to 5 tables, 2 attribute phrases, 2 group columns and 2 aggregates."""


class SchemaFiles(NamedTuple):
    """Where the candidates and the index of one schema and caps are kept."""

    candidates_file: Path
    index_file: Path


class PreparedSchema(NamedTuple):
    """A schema ready for questions: graph, candidates, index and encoder.

    candidates are in index order. encoder embeds the questions; it is the
    model the index was built with. cache is reused for question vectors.
    """

    schema: str
    graph: Graph
    candidates: list[Candidate]
    index: EmbeddingIndex
    encoder: SentenceEncoder
    cache: EmbeddingCache | None


def schema_files(work_folder: Path, schema: str, caps: Caps) -> SchemaFiles:
    """Return the candidates and index file paths of schema and caps.

    Raises ProcessingError if schema is not a plain name (no folder parts)
    or caps are not Caps of integers.
    """
    if not isinstance(schema, str) or not schema.strip():
        raise ProcessingError(f"schema must be a non-blank string, got {schema!r}")
    if Path(schema).name != schema or schema.startswith("."):
        raise ProcessingError(f"schema {schema!r} cannot be used as a file name")
    if not isinstance(caps, Caps) or not all(type(cap) is int for cap in caps):
        raise ProcessingError(f"caps must be Caps of integers, got {caps!r}")
    stem = Path(work_folder) / f"{schema}.c{'-'.join(str(cap) for cap in caps)}"
    return SchemaFiles(
        stem.with_name(stem.name + ".candidates.jsonl"),
        stem.with_name(stem.name + ".index.json"),
    )


def prepare_schema(
    settings: ConnectionSettings,
    schema: str,
    *,
    annotations_file: Path,
    work_folder: Path,
    caps: Caps = DEFAULT_CAPS,
    encoder: SentenceEncoder | None = None,
    cache: EmbeddingCache | None = None,
) -> PreparedSchema:
    """Build the graph of schema and load or build its candidates and index.

    schema replaces settings.schema_name. annotations_file is the schema's
    annotations JSON; work_folder (an existing folder) keeps the files.
    encoder defaults to the all-MiniLM-L6-v2 model. Raises ProcessingError
    (with the cause chained) for bad settings, a missing work folder, a
    schema that cannot be read or annotated, or candidates or an index that
    cannot be built or read. Messages name the database by host, port and name.
    """
    files = _check_inputs(settings, schema, work_folder, caps)
    settings = dataclasses.replace(settings, schema_name=schema)
    annotations = read_annotations(settings, Path(annotations_file))
    graph = build_annotated_graph(settings, annotations)
    encoder = MiniLMEncoder() if encoder is None else encoder
    try:
        candidates = load_or_build_candidates(files.candidates_file, graph, caps)
        index = load_or_build_index(files, graph, encoder, cache)
    except (GraphError, SentenceTemplateError, EmbeddingError) as error:
        raise ProcessingError(
            f"cannot prepare schema {schema!r} of "
            f"{settings.describe_database()}: {error}"
        ) from error
    _require_index_of_graph(index, graph, files.index_file)
    return PreparedSchema(schema, graph, candidates, index, encoder, cache)


def _check_inputs(
    settings: object, schema: str, work_folder: Path, caps: Caps
) -> SchemaFiles:
    """Raise ProcessingError for bad input, before any database work."""
    if not isinstance(settings, ConnectionSettings):
        raise ProcessingError("settings must be ConnectionSettings")
    if not isinstance(work_folder, (str, Path)) or not Path(work_folder).is_dir():
        raise ProcessingError(f"work folder {work_folder!r} is not a folder")
    return schema_files(work_folder, schema, caps)


def _require_index_of_graph(
    index: EmbeddingIndex, graph: Graph, index_file: Path
) -> None:
    """Raise ProcessingError unless the index was built from this graph."""
    if index.graph_hash != graph_hash(graph):
        raise ProcessingError(
            f"index {index_file} was built from another graph; delete it "
            "(and its .npy) or use another work folder"
        )


def load_or_build_candidates(
    candidates_file: Path, graph: Graph, caps: Caps
) -> list[Candidate]:
    """Return the candidates saved in candidates_file, or build and save them.

    They are built when the file is missing or stale (built from another
    graph or other annotations), without duplicates (see
    build_checked_candidates). Raises CandidateError if the file is
    invalid, holds other caps (it was renamed) or cannot be written, and
    GraphError if the candidates cannot be built.
    """
    if candidates_file.is_file():
        try:
            stored = load_candidates(candidates_file, graph)
        except StaleCandidatesError as error:
            logger.warning("Rebuilding stale candidates %s: %s", candidates_file, error)
        else:
            _require_caps(stored.caps, caps, candidates_file)
            return stored.candidates
    candidates = build_checked_candidates(graph, caps)
    save_candidates(candidates_file, candidates, graph, caps)
    logger.info("Saved %d candidates to %s", len(candidates), candidates_file)
    return candidates


def build_checked_candidates(graph: Graph, caps: Caps) -> list[Candidate]:
    """Build the candidates of graph, drop duplicates and log any collisions.

    Logs the counts (candidates, duplicates dropped, sentence collisions) at
    info, or as a warning with the first few collisions when there are any.
    Raises GraphError (CandidateError) if the candidates cannot be built.
    """
    check = check_candidates(build_candidates(graph, *caps))
    level = logging.WARNING if check.collision_count else logging.INFO
    logger.log(level, "Candidate build: %s", describe_check(check))
    return check.candidates


def _require_caps(stored: Caps, caps: Caps, candidates_file: Path) -> None:
    """Raise CandidateStoreError if a file holds candidates of other caps."""
    if stored != caps:
        raise CandidateStoreError(
            f"{candidates_file} holds candidates for caps {tuple(stored)}, "
            f"not {tuple(caps)}"
        )


def load_or_build_index(
    files: SchemaFiles,
    graph: Graph,
    encoder: SentenceEncoder,
    cache: EmbeddingCache | None = None,
) -> EmbeddingIndex:
    """Return the index of files.candidates_file, building it if missing or stale.

    Raises EmbeddingIndexError if an index file is invalid or of another
    model, or the index cannot be built; EmbeddingError if the encoder fails.
    """
    if files.index_file.is_file():
        try:
            return load_index(files.index_file, files.candidates_file, encoder)
        except StaleIndexError as error:
            logger.warning("Rebuilding stale index %s: %s", files.index_file, error)
    build_index(files.candidates_file, graph, encoder, files.index_file, cache)
    logger.info("Built embedding index %s", files.index_file)
    return load_index(files.index_file, files.candidates_file, encoder)
