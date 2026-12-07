"""Scoring: turn sentences into vectors so a question can be matched."""

from brutal_sql.scoring.embedder import (
    SentenceEncoder,
    embed_sentences,
    normalize_rows,
)
from brutal_sql.scoring.embedding_cache import EmbeddingCache, cache_key
from brutal_sql.scoring.errors import EmbeddingError
from brutal_sql.scoring.minilm import MINILM_MODEL_NAME, MiniLMEncoder

__all__ = [
    "SentenceEncoder",
    "embed_sentences",
    "normalize_rows",
    "EmbeddingCache",
    "cache_key",
    "EmbeddingError",
    "MINILM_MODEL_NAME",
    "MiniLMEncoder",
]
