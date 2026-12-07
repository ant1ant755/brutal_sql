"""Candidates: every sentence of a schema with the SQL it stands for."""

from brutal_sql.candidates.builder import (
    aggregation_candidate,
    aggregation_output_columns,
    build_candidates,
    plain_candidates,
)
from brutal_sql.candidates.candidate_count import (
    Caps,
    PlannedTree,
    plain_candidate_count,
    plan_candidates,
)
from brutal_sql.candidates.model import Candidate, CandidateError
from brutal_sql.candidates.store import (
    CANDIDATE_FORMAT_VERSION,
    CandidateStoreError,
    StaleCandidatesError,
    StoredCandidates,
    candidates_from_jsonl,
    candidates_to_jsonl,
    graph_hash,
    load_candidates,
    save_candidates,
)

__all__ = [
    "Caps",
    "PlannedTree",
    "plain_candidate_count",
    "plan_candidates",
    "Candidate",
    "CandidateError",
    "aggregation_candidate",
    "aggregation_output_columns",
    "build_candidates",
    "plain_candidates",
    "CANDIDATE_FORMAT_VERSION",
    "CandidateStoreError",
    "StaleCandidatesError",
    "StoredCandidates",
    "candidates_from_jsonl",
    "candidates_to_jsonl",
    "graph_hash",
    "load_candidates",
    "save_candidates",
]
