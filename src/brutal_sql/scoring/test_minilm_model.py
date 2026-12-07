"""Integration test with the real all-MiniLM-L6-v2 model; always runs (ANT-72).

The first run downloads the model (about 90 MB) into the Hugging Face cache.
"""

import numpy as np
import pytest

from brutal_sql.scoring import (
    MINILM_MODEL_NAME,
    EmbeddingCache,
    EmbeddingError,
    MiniLMEncoder,
    SentenceEncoder,
    embed_sentences,
)

ENCODER = MiniLMEncoder()
SENTENCES = [
    "how many orders did each customer place",
    "count of orders for every customer",
    "the colour of the sky at sunset",
]


def test_real_model_gives_unit_vectors_of_384_numbers() -> None:
    matrix = embed_sentences(SENTENCES, ENCODER)
    assert isinstance(ENCODER, SentenceEncoder)
    assert ENCODER.model_name == MINILM_MODEL_NAME
    assert matrix.shape == (3, 384)
    assert np.allclose(np.linalg.norm(matrix, axis=1), 1.0, atol=1e-5)


def test_real_model_gives_the_same_vector_for_the_same_sentence() -> None:
    first = embed_sentences(SENTENCES, ENCODER, EmbeddingCache())
    second = embed_sentences(SENTENCES[:1], ENCODER, EmbeddingCache())
    assert np.allclose(first[0], second[0], atol=1e-5)


def test_real_model_puts_a_paraphrase_closer_than_an_unrelated_sentence() -> None:
    matrix = embed_sentences(SENTENCES, ENCODER)
    assert float(matrix[0] @ matrix[1]) > float(matrix[0] @ matrix[2]) + 0.3


def test_real_model_second_run_hits_the_cache() -> None:
    cache = EmbeddingCache()
    embed_sentences(SENTENCES, ENCODER, cache)
    embed_sentences(SENTENCES, ENCODER, cache)
    assert (cache.hits, cache.misses) == (3, 3)


def test_unknown_model_raises_embedding_error() -> None:
    encoder = MiniLMEncoder("brutal-sql/no-such-model-for-tests")
    with pytest.raises(EmbeddingError, match="cannot load sentence model"):
        encoder.encode(["orders"])


@pytest.mark.parametrize("model_name", ["", "  ", None])
def test_minilm_encoder_rejects_a_bad_model_name(model_name: object) -> None:
    with pytest.raises(EmbeddingError):
        MiniLMEncoder(model_name)  # type: ignore[arg-type]


def test_a_failing_model_raises_embedding_error() -> None:
    encoder = MiniLMEncoder()
    encoder._model = object()  # loaded "model" without an encode method
    with pytest.raises(EmbeddingError, match="failed to encode"):
        encoder.encode(["orders"])


class BrokenModel:
    """A loaded model whose encode always fails."""

    def encode(self, sentences: list[str], convert_to_numpy: bool) -> None:
        raise RuntimeError("encode failed")


def test_injected_loader_is_used_and_a_failing_encode_is_wrapped() -> None:
    loaded: list[str] = []

    def load(model_name: str) -> BrokenModel:
        loaded.append(model_name)
        return BrokenModel()

    encoder = MiniLMEncoder("fake/model", load_model=load)
    with pytest.raises(EmbeddingError, match="fake/model failed to encode"):
        encoder.encode(["orders"])
    assert loaded == ["fake/model"]


def test_minilm_encoder_rejects_a_loader_that_is_not_callable() -> None:
    with pytest.raises(EmbeddingError, match="callable"):
        MiniLMEncoder(load_model="not callable")  # type: ignore[arg-type]
