"""Tests for embed_sentences and normalize_rows with a fake encoder (ANT-72)."""

import hashlib

import numpy as np
import pytest

from brutal_sql.scoring import (
    EmbeddingError,
    SentenceEncoder,
    embed_sentences,
    normalize_rows,
)

SENTENCES = ["customers and their orders", "products with a price", "orders"]


class FakeEncoder:
    """A tiny deterministic encoder: 8 numbers from the sentence's hash.

    It never loads a model; it counts calls and sentences encoded.
    """

    def __init__(self, model_name: str = "fake-8") -> None:
        self.model_name = model_name
        self.calls: list[list[str]] = []

    def encode(self, sentences: list[str]) -> np.ndarray:
        self.calls.append(list(sentences))
        return np.array([fake_vector(sentence) for sentence in sentences])

    @property
    def encoded_count(self) -> int:
        return sum(len(call) for call in self.calls)


def fake_vector(sentence: str) -> list[float]:
    digest = hashlib.sha256(sentence.encode("utf-8")).digest()
    return [byte - 127.5 for byte in digest[:8]]


class BrokenEncoder(FakeEncoder):
    """Returns whatever matrix it is given, to test the output checks."""

    def __init__(self, matrix: object) -> None:
        super().__init__("broken")
        self.matrix = matrix

    def encode(self, sentences: list[str]) -> np.ndarray:
        return self.matrix  # type: ignore[return-value]


def test_fake_encoder_is_a_sentence_encoder() -> None:
    assert isinstance(FakeEncoder(), SentenceEncoder)


def test_returns_one_float32_row_per_sentence_in_order() -> None:
    matrix = embed_sentences(SENTENCES, FakeEncoder())
    assert matrix.shape == (3, 8)
    assert matrix.dtype == np.float32
    expected = normalize_rows(np.array([fake_vector(s) for s in SENTENCES]))
    assert np.allclose(matrix, expected)


def test_vectors_have_unit_length() -> None:
    matrix = embed_sentences(SENTENCES, FakeEncoder())
    assert np.allclose(np.linalg.norm(matrix, axis=1), 1.0, atol=1e-6)


def test_same_sentence_gives_the_same_vector() -> None:
    first = embed_sentences(SENTENCES, FakeEncoder())
    second = embed_sentences(list(reversed(SENTENCES)), FakeEncoder())
    assert np.array_equal(first, second[::-1])


def test_duplicate_sentences_are_encoded_once() -> None:
    encoder = FakeEncoder()
    matrix = embed_sentences(["orders", "orders", "products"], encoder)
    assert np.array_equal(matrix[0], matrix[1])
    assert encoder.encoded_count == 2


def test_accepts_a_tuple() -> None:
    assert embed_sentences(tuple(SENTENCES), FakeEncoder()).shape == (3, 8)


@pytest.mark.parametrize(
    "sentences", ["orders", [], (), None, ["orders", ""], ["  "], ["orders", 3]]
)
def test_rejects_bad_sentences(sentences: object) -> None:
    with pytest.raises(EmbeddingError):
        embed_sentences(sentences, FakeEncoder())  # type: ignore[arg-type]


def test_rejects_an_object_that_is_not_an_encoder() -> None:
    with pytest.raises(EmbeddingError, match="not a SentenceEncoder"):
        embed_sentences(SENTENCES, object())  # type: ignore[arg-type]


def test_rejects_an_encoder_without_a_model_name() -> None:
    with pytest.raises(EmbeddingError, match="model_name"):
        embed_sentences(SENTENCES, FakeEncoder(model_name=""))


def test_rejects_a_cache_of_the_wrong_type() -> None:
    with pytest.raises(EmbeddingError, match="EmbeddingCache"):
        embed_sentences(SENTENCES, FakeEncoder(), cache={})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "matrix, message",
    [
        ([[1.0, 0.0]] * 3, "2-D matrix"),
        (np.ones(3), "2-D matrix"),
        (np.ones((2, 4)), "2 rows for 3 sentences"),
        (np.array([[1.0, np.nan]] * 3), "NaN"),
        (np.array([[1.0, 0.0], [0.0, 0.0], [0.0, 1.0]]), "all zeros"),
    ],
)
def test_rejects_bad_encoder_output(matrix: object, message: str) -> None:
    with pytest.raises(EmbeddingError, match=message):
        embed_sentences(SENTENCES, BrokenEncoder(matrix))


def test_normalize_rows_scales_each_row_to_unit_length() -> None:
    result = normalize_rows(np.array([[3.0, 4.0], [0.0, -2.0]]))
    assert np.allclose(result, [[0.6, 0.8], [0.0, -1.0]])
    assert result.dtype == np.float32


@pytest.mark.parametrize(
    "matrix",
    [
        [[1.0]],
        np.ones(2),
        np.empty((0, 3)),
        np.array([[np.inf, 1.0]]),
        np.zeros((1, 2)),
    ],
)
def test_normalize_rows_rejects_bad_matrices(matrix: object) -> None:
    with pytest.raises(EmbeddingError):
        normalize_rows(matrix)  # type: ignore[arg-type]


def test_normalize_rows_error_names_the_shape_not_the_values() -> None:
    with pytest.raises(EmbeddingError) as raised:
        normalize_rows(np.full(5, 7.0))
    assert "shape=(5,)" in str(raised.value) and "7." not in str(raised.value)
