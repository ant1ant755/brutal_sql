"""Scale vectors to unit length; shared by the embedder and its cache."""

import numpy as np

from brutal_sql.scoring.errors import EmbeddingError


def normalize_rows(matrix: np.ndarray) -> np.ndarray:
    """Return a float32 copy of a 2-D matrix with each row at unit length.

    Raises EmbeddingError if matrix is not a non-empty 2-D finite array or a
    row is all zeros (it has no direction).
    """
    if not isinstance(matrix, np.ndarray) or matrix.ndim != 2 or not matrix.size:
        raise EmbeddingError(f"not a non-empty 2-D matrix: {describe_array(matrix)}")
    if not np.all(np.isfinite(matrix)):
        raise EmbeddingError("matrix has NaN or infinite values")
    rows = matrix.astype(np.float64)
    lengths = np.linalg.norm(rows, axis=1, keepdims=True)
    if np.any(lengths == 0):
        raise EmbeddingError("a vector is all zeros and cannot be normalized")
    return (rows / lengths).astype(np.float32)


def describe_array(value: object) -> str:
    """Return a short description: the type, and ndim and shape for an array."""
    if isinstance(value, np.ndarray):
        return f"ndarray with ndim={value.ndim}, shape={value.shape}"
    return type(value).__name__
