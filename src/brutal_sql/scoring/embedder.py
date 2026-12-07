"""Turn sentences into unit vectors, behind a small swappable interface.

Any object with a model_name and an encode(sentences) method that returns
one row per sentence is a SentenceEncoder, so the real model (MiniLMEncoder)
and the fake used in unit tests are interchangeable. embed_sentences checks
the input, sends only the sentences missing from the cache to the encoder,
normalizes every row to unit length and returns a float32 matrix with one
row per sentence, in order.
"""

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

import numpy as np

from brutal_sql.scoring.embedding_cache import EmbeddingCache
from brutal_sql.scoring.errors import EmbeddingError


@runtime_checkable
class SentenceEncoder(Protocol):
    """A model that turns sentences into vectors (one row per sentence)."""

    model_name: str

    def encode(self, sentences: list[str]) -> np.ndarray:
        """Return a (len(sentences), dimension) array of raw vectors."""
        ...


def normalize_rows(matrix: np.ndarray) -> np.ndarray:
    """Return a float32 copy of a 2-D matrix with each row at unit length.

    Raises EmbeddingError if matrix is not a non-empty 2-D finite array or a
    row is all zeros (it has no direction).
    """
    if not isinstance(matrix, np.ndarray) or matrix.ndim != 2 or not matrix.size:
        raise EmbeddingError(f"not a non-empty 2-D matrix: {matrix!r}")
    if not np.all(np.isfinite(matrix)):
        raise EmbeddingError("matrix has NaN or infinite values")
    rows = matrix.astype(np.float64)
    lengths = np.linalg.norm(rows, axis=1, keepdims=True)
    if np.any(lengths == 0):
        raise EmbeddingError("a vector is all zeros and cannot be normalized")
    return (rows / lengths).astype(np.float32)


def embed_sentences(
    sentences: Sequence[str],
    encoder: SentenceEncoder,
    cache: EmbeddingCache | None = None,
) -> np.ndarray:
    """Return a (len(sentences), dimension) float32 matrix of unit vectors.

    With a cache, a sentence already embedded by the same model is read from
    it and never sent to the encoder again; new vectors are added to it.
    Raises EmbeddingError if sentences is not a non-empty list or tuple of
    non-empty strings, encoder is not a SentenceEncoder, or the encoder's
    output is not one finite, non-zero row per sentence.
    """
    _require_sentences(sentences)
    _require_encoder(encoder)
    cache = EmbeddingCache() if cache is None else cache
    if not isinstance(cache, EmbeddingCache):
        raise EmbeddingError(f"cache must be an EmbeddingCache: {cache!r}")
    vectors = _vectors_for(sorted(set(sentences)), encoder, cache)
    return _stack([vectors[sentence] for sentence in sentences])


def _vectors_for(
    sentences: list[str], encoder: SentenceEncoder, cache: EmbeddingCache
) -> dict[str, np.ndarray]:
    """Read each sentence from the cache; encode and cache the missing ones."""
    vectors = {
        sentence: cache.get(encoder.model_name, sentence) for sentence in sentences
    }
    missing = [sentence for sentence in sentences if vectors[sentence] is None]
    if missing:
        for sentence, vector in zip(missing, _encode(encoder, missing)):
            cache.put(encoder.model_name, sentence, vector)
            vectors[sentence] = vector
    return vectors


def _encode(encoder: SentenceEncoder, sentences: list[str]) -> np.ndarray:
    matrix = encoder.encode(list(sentences))
    if not isinstance(matrix, np.ndarray) or matrix.ndim != 2:
        raise EmbeddingError(f"{encoder.model_name} did not return a 2-D matrix")
    if matrix.shape[0] != len(sentences):
        raise EmbeddingError(
            f"{encoder.model_name} returned {matrix.shape[0]} rows "
            f"for {len(sentences)} sentences"
        )
    return normalize_rows(matrix)


def _stack(vectors: list[np.ndarray]) -> np.ndarray:
    if len({vector.shape for vector in vectors}) != 1:
        raise EmbeddingError("vectors of different lengths for one model")
    return np.stack(vectors).astype(np.float32)


def _require_sentences(sentences: Sequence[str]) -> None:
    if not isinstance(sentences, (list, tuple)) or not sentences:
        raise EmbeddingError(
            f"sentences must be a non-empty list or tuple: {sentences!r}"
        )
    for sentence in sentences:
        if not isinstance(sentence, str) or not sentence.strip():
            raise EmbeddingError(f"not a non-empty sentence: {sentence!r}")


def _require_encoder(encoder: SentenceEncoder) -> None:
    if not isinstance(encoder, SentenceEncoder):
        raise EmbeddingError(f"not a SentenceEncoder: {encoder!r}")
    name = getattr(encoder, "model_name", None)
    if not isinstance(name, str) or not name.strip():
        raise EmbeddingError(f"encoder needs a non-empty model_name: {name!r}")
