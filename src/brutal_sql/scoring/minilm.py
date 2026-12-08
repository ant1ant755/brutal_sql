"""The real sentence model: all-MiniLM-L6-v2 through sentence-transformers.

The model (about 90 MB) is downloaded once into the Hugging Face cache and
loaded lazily on the first encode, so importing brutal_sql.scoring never
imports torch and unit tests with a fake encoder never touch the model.
"""

import logging
from collections.abc import Callable
from typing import Any

import numpy as np

from brutal_sql.scoring.errors import EmbeddingError

logger = logging.getLogger(__name__)

MINILM_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
"""Hugging Face id of the model the prototype found best (384 dimensions)."""


class MiniLMEncoder:
    """A SentenceEncoder backed by a sentence-transformers model.

    model_name is any sentence-transformers model id; the default is
    all-MiniLM-L6-v2. load_model turns the model id into a model with an
    encode method; the default loads it with sentence-transformers on CPU.
    Raises EmbeddingError on encode if the model cannot be loaded or fails,
    with the original error chained.
    """

    def __init__(
        self,
        model_name: str = MINILM_MODEL_NAME,
        load_model: Callable[[str], Any] | None = None,
    ) -> None:
        if not isinstance(model_name, str) or not model_name.strip():
            raise EmbeddingError(
                f"model name must be a non-empty string: {model_name!r}"
            )
        self.model_name = model_name
        if load_model is not None and not callable(load_model):
            raise EmbeddingError(f"load_model must be callable: {load_model!r}")
        self._load_model = load_model or load_sentence_transformer
        self._model: Any = None

    def encode(self, sentences: list[str]) -> np.ndarray:
        """Return one raw float32 vector per sentence (not yet normalized)."""
        model = self._load()
        try:
            matrix = model.encode(list(sentences), convert_to_numpy=True)
        except Exception as error:
            raise EmbeddingError(f"{self.model_name} failed to encode") from error
        return np.asarray(matrix, dtype=np.float32)

    def _load(self) -> Any:
        if self._model is None:
            logger.info("Loading sentence model %s", self.model_name)
            try:
                self._model = self._load_model(self.model_name)
            except Exception as error:
                raise EmbeddingError(
                    f"cannot load sentence model {self.model_name}"
                ) from error
        return self._model


def load_sentence_transformer(model_name: str) -> Any:
    """Load a sentence-transformers model on CPU (imports torch on first use)."""
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name, device="cpu")
