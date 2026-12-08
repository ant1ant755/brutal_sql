"""The embedding index of a schema: one unit vector per candidate sentence.

build_index embeds every candidate sentence of a candidates file once and
writes the vectors, aligned with the candidate ids in file order, so
retrieval only has to embed the question. Candidates that share a sentence
share one embedding (embed_sentences sends each distinct sentence to the
encoder once and reuses the cache).

The index remembers the SHA-256 of the whole candidates file it was built
from. load_index refuses (StaleIndexError) an index whose candidates file
has changed since: rebuilt with another graph, other annotations or other
caps. Rebuilding the same candidates gives the same bytes, so the index
stays valid. Loading also needs the encoder that will embed the question,
and refuses an index built with another model. See index_store for the file format.
"""

from pathlib import Path
from typing import NamedTuple

import numpy as np

from brutal_sql.candidates import (
    CandidateError,
    StoredCandidates,
    candidates_from_jsonl,
    graph_hash,
)
from brutal_sql.graph import Graph
from brutal_sql.scoring.embedder import SentenceEncoder, embed_sentences
from brutal_sql.scoring.embedding_cache import EmbeddingCache
from brutal_sql.scoring.errors import EmbeddingIndexError, StaleIndexError
from brutal_sql.scoring.index_store import (
    INDEX_FORMAT_VERSION,
    read_sidecar,
    read_vectors,
    sha256_of,
    vectors_path,
    write_index_files,
)


class EmbeddingIndex(NamedTuple):
    """The candidate ids in file order and their read-only unit vectors.

    Row i of vectors is the embedding of the sentence of candidate_ids[i].
    """

    candidate_ids: tuple[str, ...]
    vectors: np.ndarray
    model_name: str
    candidates_sha256: str
    graph_hash: str


def build_index(
    candidates_file: Path,
    graph: Graph,
    encoder: SentenceEncoder,
    index_file: Path,
    cache: EmbeddingCache | None = None,
) -> Path:
    """Embed every candidate of candidates_file and write index_file (.json + .npy).

    The candidates file is read and checked against graph as load_candidates
    does. With a cache, sentences already in it are not encoded again.
    Returns index_file. Raises EmbeddingIndexError if index_file does not end
    in .json, the candidates file cannot be read, is invalid or stale (the
    candidate error is chained), has no candidates, or the index cannot be
    written; EmbeddingError for a bad encoder, cache or encoder output.
    """
    vectors_path(index_file)
    data = _read_bytes(candidates_file)
    stored = _parse_candidates(data, candidates_file, graph)
    if not stored.candidates:
        raise EmbeddingIndexError(f"{candidates_file} has no candidates to embed")
    sentences = [candidate.sentence for candidate in stored.candidates]
    vectors = embed_sentences(sentences, encoder, cache)
    sidecar = {
        "format_version": INDEX_FORMAT_VERSION,
        "model_name": encoder.model_name,
        "candidates_sha256": sha256_of(data),
        "graph_hash": graph_hash(graph),
        "dimension": int(vectors.shape[1]),
        "candidate_ids": [candidate.candidate_id for candidate in stored.candidates],
    }
    write_index_files(Path(index_file), sidecar, vectors)
    return Path(index_file)


def load_index(
    index_file: Path, candidates_file: Path, encoder: SentenceEncoder
) -> EmbeddingIndex:
    """Read an index written by build_index, checked against its candidates.

    encoder is the encoder that will embed the question; it must be the
    model the index was built with, or the scores would not be comparable.
    Raises StaleIndexError if candidates_file is not byte-for-byte the file
    the index was built from (rebuild the index), and EmbeddingIndexError if
    encoder is not a SentenceEncoder or is another model, or a file cannot
    be read or is not a valid index.
    """
    sidecar = read_sidecar(index_file)
    if sha256_of(_read_bytes(candidates_file)) != sidecar["candidates_sha256"]:
        raise StaleIndexError(
            f"stale index {index_file}: {candidates_file} changed since the index "
            "was built; rebuild the index"
        )
    _require_same_model(encoder, sidecar["model_name"])
    ids = tuple(sidecar["candidate_ids"])
    vectors = read_vectors(
        index_file, len(ids), sidecar["dimension"], sidecar["vectors_sha256"]
    )
    return EmbeddingIndex(
        ids,
        vectors,
        sidecar["model_name"],
        sidecar["candidates_sha256"],
        sidecar["graph_hash"],
    )


def _require_same_model(encoder: SentenceEncoder, model_name: str) -> None:
    """Raise EmbeddingIndexError unless encoder is the index's model."""
    if not isinstance(encoder, SentenceEncoder):
        raise EmbeddingIndexError(f"not a SentenceEncoder: {encoder!r}")
    if encoder.model_name != model_name:
        raise EmbeddingIndexError(
            f"index was built with {model_name!r}, not {encoder.model_name!r}; "
            "load it with the same model or rebuild the index"
        )


def _read_bytes(path: Path) -> bytes:
    """Return the bytes of a file; raise EmbeddingIndexError if it cannot be read."""
    if not isinstance(path, (str, Path)):
        raise EmbeddingIndexError(f"not a file path: {path!r}")
    try:
        return Path(path).read_bytes()
    except OSError as error:
        raise EmbeddingIndexError(f"cannot read {path}") from error


def _parse_candidates(data: bytes, path: Path, graph: Graph) -> StoredCandidates:
    """Decode and check the candidates file, wrapping its errors."""
    try:
        return candidates_from_jsonl(data.decode("utf-8"), graph)
    except UnicodeDecodeError as error:
        raise EmbeddingIndexError(f"{path} is not UTF-8 text") from error
    except CandidateError as error:
        raise EmbeddingIndexError(f"cannot index {path}: {error}") from error
