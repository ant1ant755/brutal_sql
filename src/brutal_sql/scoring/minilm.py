"""The real sentence model: all-MiniLM-L6-v2 through sentence-transformers.

The model (about 90 MB) is downloaded once into the Hugging Face cache and
loaded lazily on the first encode, so importing brutal_sql.scoring never
imports torch and unit tests with a fake encoder never touch the model.
"""

import logging
from typing import Any

import numpy as np

from brutal_sql.scoring.errors import EmbeddingError

logger = logging.getLogger(__name__)

MINILM_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
"""Hugging Face id of the model the prototype found best (384 dimensions)."""


class MiniLMEncoder:
    """A SentenceEncoder backed by a sentence-transformers model.

    model_name is any sentence-transformers model id; the default is
    all-MiniLM-L6-v2. Raises EmbeddingError on encode if the model cannot be
    loaded or fails, with the original error chained.
    """

    def __init__(self, model_name: str = MINILM_MODEL_NAME) -> None:
        if not isinstance(model_name, str) or not model_name.strip():
            raise EmbeddingError(
                f"model name must be a non-empty string: {model_name!r}"
            )
        self.model_name = model_name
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
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name, device="cpu")
            except Exception as error:
                raise EmbeddingError(
                    f"cannot load sentence model {self.model_name}"
                ) from error
        return self._model
