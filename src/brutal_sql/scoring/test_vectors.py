"""Regression tests for normalize_rows at the edges of float64 (ANT-73).

ANT-72's review found that rows near 1e308 overflowed to an all-zero row
with no error, and rows near 1e-160 got a norm of 1.0000055.
"""

import numpy as np
import pytest

from brutal_sql.scoring import EmbeddingCache, EmbeddingError, normalize_rows


def norms(matrix: np.ndarray) -> np.ndarray:
    return np.linalg.norm(matrix.astype(np.float64), axis=1)


def test_huge_values_give_unit_rows_not_zeros() -> None:
    unit = normalize_rows(np.array([[1e308, 1e308], [-1e308, 1e308]]))
    assert np.allclose(np.abs(unit), np.sqrt(0.5), atol=1e-6)
    assert np.allclose(norms(unit), 1.0, atol=1e-6)


def test_huge_and_small_values_in_one_row_give_a_finite_unit_row() -> None:
    unit = normalize_rows(np.array([[-1e308, 1.0, 0.0]]))
    assert np.all(np.isfinite(unit))
    assert np.allclose(unit, [[-1.0, 0.0, 0.0]], atol=1e-6)


def test_tiny_values_give_an_exact_unit_norm() -> None:
    unit = normalize_rows(np.array([[1e-160, 1e-160], [3e-160, 4e-160]]))
    assert np.allclose(norms(unit), 1.0, atol=1e-6)
    assert np.allclose(unit[1], [0.6, 0.8], atol=1e-6)


def test_ordinary_rows_keep_their_direction() -> None:
    unit = normalize_rows(np.array([[3.0, 4.0], [0.0, -2.0]]))
    assert np.allclose(unit, [[0.6, 0.8], [0.0, -1.0]])
    assert unit.dtype == np.float32


def test_cache_stores_a_unit_vector_for_huge_values() -> None:
    cache = EmbeddingCache()
    cache.put("fake", "orders", np.array([1e308, 1e308, 0.0]))
    stored = cache.get("fake", "orders")
    assert stored is not None and np.any(stored != 0)
    assert np.isclose(np.linalg.norm(stored), 1.0, atol=1e-6)


@pytest.mark.parametrize(
    "matrix, message",
    [
        (np.array([[0.0, 0.0], [1.0, 0.0]]), "all zeros"),
        (np.array([[1e308, np.inf]]), "NaN or infinite"),
        (np.array([[np.nan, 1.0]]), "NaN or infinite"),
        (np.zeros((0, 3)), "2-D matrix"),
    ],
)
def test_rejects_rows_that_cannot_be_normalized(
    matrix: np.ndarray, message: str
) -> None:
    with pytest.raises(EmbeddingError, match=message):
        normalize_rows(matrix)


def test_cache_still_rejects_a_zero_vector() -> None:
    with pytest.raises(EmbeddingError, match="all zeros"):
        EmbeddingCache().put("fake", "orders", np.zeros(4, dtype=np.float32))


def test_tiny_values_give_a_unit_norm_with_no_relative_tolerance() -> None:
    unit = normalize_rows(np.array([[1e-160, 1e-160], [3e-160, 4e-160]]))
    np.testing.assert_allclose(norms(unit), 1.0, rtol=0, atol=1e-6)
    np.testing.assert_allclose(unit[1], [0.6, 0.8], rtol=0, atol=1e-6)


@pytest.mark.parametrize("value", [1e-162, 1e-170, 5e-324])
def test_tiny_non_zero_values_are_not_mistaken_for_zeros(value: float) -> None:
    unit = normalize_rows(np.array([[value, 0.0]]))
    np.testing.assert_allclose(unit, [[1.0, 0.0]], rtol=0, atol=1e-6)
