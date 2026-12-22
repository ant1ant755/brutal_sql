"""Tests for cosine_scores, shared by retrieval and re-scoring (ANT-106)."""

import numpy as np
import pytest

from brutal_sql.scoring import cosine_scores


def test_scores_are_the_dot_product_of_each_row_with_the_question() -> None:
    vectors = np.array([[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0]], dtype=np.float32)
    scores = cosine_scores(vectors, np.array([1.0, 0.0], dtype=np.float32))
    assert scores.tolist() == [1.0, 0.0, -1.0]
    assert scores.dtype == np.float64


def test_scores_out_of_range_are_clipped_to_minus_1_and_1() -> None:
    vectors = np.array([[2.0, 0.0], [-3.0, 0.0]])
    assert cosine_scores(vectors, np.array([1.0, 0.0])).tolist() == [1.0, -1.0]


def test_vectors_of_another_length_are_refused() -> None:
    with pytest.raises(ValueError):
        cosine_scores(np.ones((2, 3)), np.ones(2))
