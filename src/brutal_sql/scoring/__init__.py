"""Scoring: turn sentences into vectors and match a question against them."""

from brutal_sql.scoring.embedder import (
    SentenceEncoder,
    embed_sentences,
    normalize_rows,
)
from brutal_sql.scoring.embedding_cache import EmbeddingCache, cache_key
from brutal_sql.scoring.errors import (
    EmbeddingError,
    EmbeddingIndexError,
    RetrievalError,
    StaleIndexError,
)
from brutal_sql.scoring.index import EmbeddingIndex, build_index, load_index
from brutal_sql.scoring.index_store import INDEX_FORMAT_VERSION, vectors_path
from brutal_sql.scoring.minilm import MINILM_MODEL_NAME, MiniLMEncoder
from brutal_sql.scoring.retrieve import (
    DEFAULT_TOP_K,
    Match,
    check_question,
    cosine_scores,
    retrieve,
)
from brutal_sql.scoring.threshold import (
    DEFAULT_MIN_SCORE,
    check_min_score,
    meets_min_score,
)

__all__ = [
    "SentenceEncoder",
    "embed_sentences",
    "normalize_rows",
    "EmbeddingCache",
    "cache_key",
    "EmbeddingError",
    "EmbeddingIndexError",
    "RetrievalError",
    "StaleIndexError",
    "EmbeddingIndex",
    "build_index",
    "load_index",
    "INDEX_FORMAT_VERSION",
    "vectors_path",
    "MINILM_MODEL_NAME",
    "MiniLMEncoder",
    "DEFAULT_TOP_K",
    "Match",
    "check_question",
    "cosine_scores",
    "retrieve",
    "DEFAULT_MIN_SCORE",
    "check_min_score",
    "meets_min_score",
]
