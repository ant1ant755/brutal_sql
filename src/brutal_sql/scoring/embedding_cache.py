"""An in-memory cache of sentence vectors, keyed by model name and sentence.

The key is the SHA-256 of the model name and the sentence, so the same
sentence embedded by another model is a different entry and a changed
sentence is a new one. Hits and misses are counted so callers (and tests)
can see that a second run over the same sentences embedded nothing.
"""

import hashlib

import numpy as np

from brutal_sql.scoring.errors import EmbeddingError
from brutal_sql.scoring.vectors import describe_array, normalize_rows


def cache_key(model_name: str, sentence: str) -> str:
    """Return "sha256:<hex>" of the model name and the sentence.

    Raises EmbeddingError if either is not a non-empty string.
    """
    for label, value in (("model name", model_name), ("sentence", sentence)):
        if not isinstance(value, str) or not value.strip():
            raise EmbeddingError(f"{label} must be a non-empty string: {value!r}")
    text = f"{len(model_name)}:{model_name}\n{sentence}"
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


class EmbeddingCache:
    """Unit-length vectors already computed, looked up by (model name, sentence)."""

    def __init__(self) -> None:
        self._vectors: dict[str, np.ndarray] = {}
        self.hits = 0
        self.misses = 0

    def __len__(self) -> int:
        return len(self._vectors)

    def get(self, model_name: str, sentence: str) -> np.ndarray | None:
        """Return the cached vector, or None; counts a hit or a miss."""
        vector = self._vectors.get(cache_key(model_name, sentence))
        if vector is None:
            self.misses += 1
        else:
            self.hits += 1
        return vector

    def put(self, model_name: str, sentence: str, vector: np.ndarray) -> None:
        """Store a read-only unit-length copy of a 1-D vector.

        The vector is normalized before it is stored, so every vector the
        cache returns has unit length. Raises EmbeddingError if vector is not
        a non-empty 1-D finite array, or is all zeros.
        """
        if not isinstance(vector, np.ndarray) or vector.ndim != 1 or not vector.size:
            raise EmbeddingError(
                f"vector must be a non-empty 1-D array: {describe_array(vector)}"
            )
        stored = normalize_rows(vector[np.newaxis, :])[0]
        stored.setflags(write=False)
        self._vectors[cache_key(model_name, sentence)] = stored
