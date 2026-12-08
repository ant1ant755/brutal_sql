"""Scoring: turn sentences into vectors so a question can be matched."""

from brutal_sql.scoring.embedder import (
    SentenceEncoder,
    embed_sentences,
    normalize_rows,
)
from brutal_sql.scoring.embedding_cache import EmbeddingCache, cache_key
from brutal_sql.scoring.errors import (
    EmbeddingError,
    EmbeddingIndexError,
    StaleIndexError,
)
from brutal_sql.scoring.index import EmbeddingIndex, build_index, load_index
from brutal_sql.scoring.index_store import INDEX_FORMAT_VERSION, vectors_path
from brutal_sql.scoring.minilm import MINILM_MODEL_NAME, MiniLMEncoder

__all__ = [
    "SentenceEncoder",
    "embed_sentences",
    "normalize_rows",
    "EmbeddingCache",
    "cache_key",
    "EmbeddingError",
    "EmbeddingIndexError",
    "StaleIndexError",
    "EmbeddingIndex",
    "build_index",
    "load_index",
    "INDEX_FORMAT_VERSION",
    "vectors_path",
    "MINILM_MODEL_NAME",
    "MiniLMEncoder",
]
