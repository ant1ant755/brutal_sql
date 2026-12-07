"""Tests for the embedding cache and its key (ANT-72)."""

import numpy as np
import pytest

from brutal_sql.scoring import (
    EmbeddingCache,
    EmbeddingError,
    cache_key,
    embed_sentences,
)
from brutal_sql.scoring.test_embedder import SENTENCES, FakeEncoder


def test_second_run_hits_cache_for_every_sentence() -> None:
    encoder, cache = FakeEncoder(), EmbeddingCache()
    first = embed_sentences(SENTENCES, encoder, cache)
    assert (cache.hits, cache.misses, len(cache)) == (0, 3, 3)
    second = embed_sentences(SENTENCES, encoder, cache)
    assert (cache.hits, cache.misses) == (3, 3)
    assert len(encoder.calls) == 1
    assert np.array_equal(first, second)


def test_only_new_sentences_are_encoded() -> None:
    encoder, cache = FakeEncoder(), EmbeddingCache()
    embed_sentences(SENTENCES[:2], encoder, cache)
    embed_sentences(SENTENCES, encoder, cache)
    assert encoder.calls[1] == [SENTENCES[2]]
    assert len(cache) == 3


def test_another_model_does_not_reuse_the_cache() -> None:
    cache = EmbeddingCache()
    embed_sentences(SENTENCES, FakeEncoder("fake-a"), cache)
    other = FakeEncoder("fake-b")
    embed_sentences(SENTENCES, other, cache)
    assert other.encoded_count == 3
    assert len(cache) == 6


def test_cache_key_depends_on_model_and_sentence() -> None:
    key = cache_key("model", "orders")
    assert key.startswith("sha256:") and len(key) == 7 + 64
    assert key == cache_key("model", "orders")
    assert key != cache_key("model", "orders ")
    assert key != cache_key("other", "orders")
    assert cache_key("a", "b\nc") != cache_key("a\nb", "c")


@pytest.mark.parametrize(
    "model_name, sentence", [("", "orders"), ("m", ""), (None, "orders"), ("m", 1)]
)
def test_cache_key_rejects_bad_values(model_name: object, sentence: object) -> None:
    with pytest.raises(EmbeddingError):
        cache_key(model_name, sentence)  # type: ignore[arg-type]


def test_get_returns_a_read_only_copy_of_what_was_put() -> None:
    cache = EmbeddingCache()
    vector = np.array([0.6, 0.8])
    cache.put("m", "orders", vector)
    vector[0] = 9.0
    stored = cache.get("m", "orders")
    assert stored is not None and np.allclose(stored, [0.6, 0.8])
    with pytest.raises(ValueError):
        stored[0] = 1.0


def test_get_of_an_unknown_sentence_is_a_miss() -> None:
    cache = EmbeddingCache()
    assert cache.get("m", "orders") is None
    assert (cache.hits, cache.misses) == (0, 1)


@pytest.mark.parametrize(
    "vector", [[0.6, 0.8], np.ones((1, 2)), np.array([]), np.array([np.nan, 1.0])]
)
def test_put_rejects_bad_vectors(vector: object) -> None:
    with pytest.raises(EmbeddingError):
        EmbeddingCache().put("m", "orders", vector)  # type: ignore[arg-type]


def test_cached_vector_of_another_length_is_refused() -> None:
    cache = EmbeddingCache()
    cache.put("fake-8", SENTENCES[0], np.array([0.6, 0.8]))
    with pytest.raises(EmbeddingError, match="different lengths"):
        embed_sentences(SENTENCES, FakeEncoder(), cache)


def test_put_stores_a_unit_length_copy() -> None:
    cache = EmbeddingCache()
    cache.put("m", "orders", np.full(8, 5.0))
    stored = cache.get("m", "orders")
    assert stored is not None
    assert np.isclose(np.linalg.norm(stored), 1.0, atol=1e-6)
    assert stored.dtype == np.float32


def test_put_rejects_a_zero_vector() -> None:
    with pytest.raises(EmbeddingError, match="all zeros"):
        EmbeddingCache().put("m", "orders", np.zeros(8))


def test_put_rejects_an_infinite_vector() -> None:
    with pytest.raises(EmbeddingError, match="NaN or infinite"):
        EmbeddingCache().put("m", "orders", np.array([np.inf, 1.0]))


def test_put_rejection_does_not_echo_the_vector() -> None:
    with pytest.raises(EmbeddingError) as raised:
        EmbeddingCache().put("m", "orders", np.ones((2, 3)))
    assert "shape=(2, 3)" in str(raised.value)
    assert "1." not in str(raised.value)


def test_a_zero_vector_never_reaches_the_cache_or_the_result() -> None:
    cache = EmbeddingCache()
    with pytest.raises(EmbeddingError):
        cache.put("fake-8", "orders", np.zeros(8))
    matrix = embed_sentences(["orders"], FakeEncoder(), cache)
    assert np.isclose(np.linalg.norm(matrix[0]), 1.0, atol=1e-6)


def test_a_vector_not_of_unit_length_comes_back_at_unit_length() -> None:
    cache = EmbeddingCache()
    cache.put("fake-8", "orders", np.full(8, 5.0))
    encoder = FakeEncoder()
    matrix = embed_sentences(["orders"], encoder, cache)
    assert np.allclose(matrix[0], np.full(8, 1 / np.sqrt(8)), atol=1e-6)
    assert not encoder.calls
