"""Candidates: every sentence of a schema with the SQL it stands for."""

from brutal_sql.candidates.builder import (
    aggregation_candidate,
    aggregation_output_columns,
    build_candidates,
    plain_candidates,
)
from brutal_sql.candidates.model import Candidate, CandidateError

__all__ = [
    "Candidate",
    "CandidateError",
    "aggregation_candidate",
    "aggregation_output_columns",
    "build_candidates",
    "plain_candidates",
]
