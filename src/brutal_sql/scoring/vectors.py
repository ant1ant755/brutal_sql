"""Scale vectors to unit length; shared by the embedder, its cache and the index.

Each row is first divided by its largest absolute value, so its norm is taken
over numbers between -1 and 1: values near 1e308 do not overflow to infinity
and values near 1e-160 do not lose precision when squared.
"""

import numpy as np

from brutal_sql.scoring.errors import EmbeddingError


def normalize_rows(matrix: np.ndarray) -> np.ndarray:
    """Return a float32 copy of a 2-D matrix with each row at unit length.

    Raises EmbeddingError if matrix is not a non-empty 2-D finite array, a
    row is all zeros (it has no direction), or a row cannot be brought to a
    finite, non-zero unit vector.
    """
    if not isinstance(matrix, np.ndarray) or matrix.ndim != 2 or not matrix.size:
        raise EmbeddingError(f"not a non-empty 2-D matrix: {describe_array(matrix)}")
    if not np.all(np.isfinite(matrix)):
        raise EmbeddingError("matrix has NaN or infinite values")
    scaled = _scale_by_largest_value(matrix.astype(np.float64))
    lengths = np.linalg.norm(scaled, axis=1, keepdims=True)
    unit = (scaled / lengths).astype(np.float32)
    _require_unit_rows(unit)
    return unit


def _scale_by_largest_value(rows: np.ndarray) -> np.ndarray:
    """Divide each row by its largest absolute value; raise on an all-zero row."""
    largest = np.max(np.abs(rows), axis=1, keepdims=True)
    if np.any(largest == 0):
        raise EmbeddingError("a vector is all zeros and cannot be normalized")
    return rows / largest


def _require_unit_rows(unit: np.ndarray) -> None:
    """Raise EmbeddingError if a normalized row is not finite or is all zeros.

    Defensive: after scaling, every row has an entry of 1, so this cannot
    happen today; it guards the float32 cast against a future change.
    """
    if not np.all(np.isfinite(unit)):
        raise EmbeddingError("a vector has NaN or infinite values after normalizing")
    if np.any(np.all(unit == 0, axis=1)):
        raise EmbeddingError("a vector is all zeros after normalizing")


def describe_array(value: object) -> str:
    """Return a short description: the type, and ndim and shape for an array."""
    if isinstance(value, np.ndarray):
        return f"ndarray with ndim={value.ndim}, shape={value.shape}"
    return type(value).__name__
