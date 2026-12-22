"""Top-k retrieval: the candidates whose sentences are closest to a question.

retrieve embeds the question with the encoder the index was built with and
scores every candidate by cosine similarity (the dot product of two unit
vectors). Matches come best first: by score, highest first, then by
candidate id, so equal scores (candidates sharing a sentence) always come
in the same order. The index and the candidates must list the same ids in
the same order, or the scores would be paired with the wrong candidates.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from brutal_sql.candidates import Candidate
from brutal_sql.scoring.embedder import SentenceEncoder, embed_sentences
from brutal_sql.scoring.embedding_cache import EmbeddingCache
from brutal_sql.scoring.errors import RetrievalError
from brutal_sql.scoring.index import EmbeddingIndex

DEFAULT_TOP_K = 10


@dataclass(frozen=True)
class Match:
    """One retrieved candidate, its cosine score (-1 to 1) and its rank (from 1)."""

    candidate: Candidate
    score: float
    rank: int


def retrieve(
    question: str,
    index: EmbeddingIndex,
    candidates: Sequence[Candidate],
    k: int = DEFAULT_TOP_K,
    *,
    encoder: SentenceEncoder,
    cache: EmbeddingCache | None = None,
) -> list[Match]:
    """Return the min(k, total) candidates closest to question, best first.

    encoder embeds the question and must be the index's model. candidates
    are the ones the index was built from, in the same order. Raises
    RetrievalError if question is not a non-blank string, k is not an
    integer of at least 1, index is not an EmbeddingIndex, encoder is
    another model, or the candidate ids differ from the index's ids;
    EmbeddingError if the encoder fails.
    """
    check_question(question, k)
    _require_index(index, encoder)
    _require_same_ids(index, candidates)
    question_vector = embed_sentences([question], encoder, cache)[0]
    scores = cosine_scores(index.vectors, question_vector)
    order = _best_first(scores, index.candidate_ids)[:k]
    return [
        Match(candidates[position], float(scores[position]), rank)
        for rank, position in enumerate(order, start=1)
    ]


def cosine_scores(vectors: np.ndarray, question_vector: np.ndarray) -> np.ndarray:
    """Return the dot product of each unit row with the question, in [-1, 1].

    Retrieval and re-scoring (runtime.answer) both score with it, so a
    sentence gets the same score from either.
    """
    scores = vectors.astype(np.float64) @ question_vector.astype(np.float64)
    return np.clip(scores, -1.0, 1.0)


def _best_first(scores: np.ndarray, candidate_ids: tuple[str, ...]) -> np.ndarray:
    """Return row positions sorted by score (highest first), then by id."""
    id_order = np.empty(len(candidate_ids), dtype=np.int64)
    id_order[sorted(range(len(candidate_ids)), key=candidate_ids.__getitem__)] = (
        np.arange(len(candidate_ids))
    )
    return np.lexsort((id_order, -scores))


def check_question(question: object, k: object) -> None:
    """Raise RetrievalError unless question is non-blank text and k is an int >= 1.

    retrieve calls it first; callers can call it before any costly work.
    """
    _require_question(question)
    _require_k(k)


def _require_question(question: object) -> None:
    if not isinstance(question, str) or not question.strip():
        raise RetrievalError(
            f"the question must be a non-empty string, got {question!r}"
        )


def _require_k(k: object) -> None:
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise RetrievalError(f"k must be an integer of at least 1, got {k!r}")


def _require_index(index: object, encoder: SentenceEncoder) -> None:
    if not isinstance(index, EmbeddingIndex):
        raise RetrievalError(f"not an EmbeddingIndex: {type(index).__name__}")
    model_name = getattr(encoder, "model_name", None)
    if model_name != index.model_name:
        raise RetrievalError(
            f"index was built with {index.model_name!r}, not {model_name!r}; "
            "embed the question with the same model"
        )


def _require_same_ids(index: EmbeddingIndex, candidates: Sequence[Candidate]) -> None:
    """Raise RetrievalError unless candidates have the index's ids, in order."""
    if not isinstance(candidates, (list, tuple)):
        raise RetrievalError(
            f"candidates must be a list or tuple: {type(candidates).__name__}"
        )
    for candidate in candidates:
        if not isinstance(candidate, Candidate):
            raise RetrievalError(f"not a Candidate: {candidate!r}")
    ids = tuple(candidate.candidate_id for candidate in candidates)
    if ids != index.candidate_ids:
        raise RetrievalError(
            f"the {len(ids)} candidates do not match the {len(index.candidate_ids)} "
            "candidate ids of the index (other ids or another order); "
            "rebuild the index"
        )
