"""Errors raised while turning sentences into vectors."""


class EmbeddingError(Exception):
    """Raised when sentences cannot be embedded or a vector is not valid."""


class EmbeddingIndexError(EmbeddingError):
    """Raised when an embedding index cannot be built, written or read back."""


class StaleIndexError(EmbeddingIndexError):
    """Raised when an index was built from another version of its candidates file."""


class RetrievalError(EmbeddingError):
    """Raised when a question cannot be matched against a schema's candidates."""
