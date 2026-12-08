"""Answer a question on a schema: its best-matching candidates, best first.

answer_question is the first question -> SQL step. It builds the schema's
annotated graph, then loads its candidates and embedding index from a work
folder, building whichever is missing or out of date:

    <work_folder>/<schema>.candidates.jsonl   the candidates (see candidates.store)
    <work_folder>/<schema>.index.json + .npy  their embeddings (see scoring.index)

The candidates are rebuilt when their file is stale (another graph or other
annotations) or was built with other caps; the index is rebuilt when its
candidates file changed. Then retrieve returns the top k matches.
"""

import dataclasses
import logging
from pathlib import Path
from typing import NamedTuple

from brutal_sql.candidates import (
    Candidate,
    Caps,
    StaleCandidatesError,
    build_candidates,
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
    DEFAULT_TOP_K,
    EmbeddingCache,
    EmbeddingError,
    EmbeddingIndex,
    Match,
    MiniLMEncoder,
    SentenceEncoder,
    StaleIndexError,
    build_index,
    check_question,
    load_index,
    retrieve,
)
from brutal_sql.sentences.templates import SentenceTemplateError

logger = logging.getLogger(__name__)

DEFAULT_CAPS = Caps(5, 2, 2, 2, MAX_CANDIDATES)
"""Up to 5 tables, 2 attribute phrases, 2 group columns and 2 aggregates."""


class SchemaFiles(NamedTuple):
    """Where the candidates and the index of one schema are kept."""

    candidates_file: Path
    index_file: Path


def schema_files(work_folder: Path, schema: str) -> SchemaFiles:
    """Return the candidates and index file paths of schema in work_folder.

    Raises ProcessingError if schema is not a plain name (no folder parts).
    """
    if not isinstance(schema, str) or not schema.strip():
        raise ProcessingError(f"schema must be a non-blank string, got {schema!r}")
    if Path(schema).name != schema or schema.startswith("."):
        raise ProcessingError(f"schema {schema!r} cannot be used as a file name")
    folder = Path(work_folder)
    return SchemaFiles(
        folder / f"{schema}.candidates.jsonl", folder / f"{schema}.index.json"
    )


def answer_question(
    settings: ConnectionSettings,
    schema: str,
    question: str,
    k: int = DEFAULT_TOP_K,
    *,
    annotations_file: Path,
    work_folder: Path,
    caps: Caps = DEFAULT_CAPS,
    encoder: SentenceEncoder | None = None,
    cache: EmbeddingCache | None = None,
) -> list[Match]:
    """Return the min(k, total) candidates of schema closest to question.

    schema replaces settings.schema_name. annotations_file is the schema's
    annotations JSON; work_folder keeps its candidates and index files.
    encoder defaults to the all-MiniLM-L6-v2 model. Raises ProcessingError
    (with the cause chained) for an empty question, a k below 1, a schema
    that cannot be read or annotated, or candidates or an index that cannot
    be built or read. Messages name the database only by host, port and name.
    """
    _check_inputs(settings, question, k)
    settings = dataclasses.replace(settings, schema_name=schema)
    files = schema_files(work_folder, schema)
    annotations = read_annotations(settings, Path(annotations_file))
    graph = build_annotated_graph(settings, annotations)
    encoder = MiniLMEncoder() if encoder is None else encoder
    try:
        candidates = load_or_build_candidates(files.candidates_file, graph, caps)
        index = load_or_build_index(files, graph, encoder, cache)
        return retrieve(question, index, candidates, k, encoder=encoder, cache=cache)
    except (GraphError, SentenceTemplateError, EmbeddingError) as error:
        raise ProcessingError(
            f"cannot answer a question on schema {schema!r} of "
            f"{settings.describe_database()}: {error}"
        ) from error


def _check_inputs(settings: object, question: object, k: object) -> None:
    """Raise ProcessingError for bad settings, question or k, before any work."""
    if not isinstance(settings, ConnectionSettings):
        raise ProcessingError("settings must be ConnectionSettings")
    try:
        check_question(question, k)
    except EmbeddingError as error:
        raise ProcessingError(f"cannot answer: {error}") from error


def load_or_build_candidates(
    candidates_file: Path, graph: Graph, caps: Caps
) -> list[Candidate]:
    """Return the candidates saved in candidates_file, or build and save them.

    They are built when the file is missing, stale (built from another graph
    or other annotations) or holds candidates of other caps. Raises
    CandidateError if the file is invalid or cannot be written, and
    GraphError if the candidates cannot be built.
    """
    if candidates_file.is_file():
        try:
            stored = load_candidates(candidates_file, graph)
        except StaleCandidatesError as error:
            logger.info("Rebuilding stale candidates %s: %s", candidates_file, error)
        else:
            if stored.caps == caps:
                return stored.candidates
            logger.info("Rebuilding %s for caps %s", candidates_file, tuple(caps))
    candidates = build_candidates(graph, *caps)
    save_candidates(candidates_file, candidates, graph, caps)
    logger.info("Saved %d candidates to %s", len(candidates), candidates_file)
    return candidates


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
            logger.info("Rebuilding stale index %s: %s", files.index_file, error)
    build_index(files.candidates_file, graph, encoder, files.index_file, cache)
    logger.info("Built embedding index %s", files.index_file)
    return load_index(files.index_file, files.candidates_file, encoder)
