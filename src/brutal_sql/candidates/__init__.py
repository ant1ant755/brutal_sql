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
    candidate_trees,
    candidate_trees_of,
    plain_candidate_count,
    plan_candidates,
    plan_trees,
)
from brutal_sql.candidates.collisions import (
    CandidateCheck,
    SentenceCollision,
    check_candidates,
    describe_check,
    drop_duplicate_candidates,
    find_sentence_collisions,
)
from brutal_sql.candidates.filling import fill_candidate
from brutal_sql.candidates.model import Candidate, CandidateError
from brutal_sql.candidates.output_columns import (
    ZERO_FILLED_SUFFIX,
    is_zero_filled,
    mark_zero_filled,
    plain_output_columns,
    unmarked_column,
)
from brutal_sql.candidates.recursive import (
    RecursiveCandidate,
    fill_recursive_candidate,
    recursive_candidate,
    recursive_candidates,
    recursive_search_candidates,
    searchable_recursive_candidate,
)
from brutal_sql.candidates.searchable_plan import (
    SearchablePlan,
    plan_searchable_candidates,
    value_slot_trees,
)
from brutal_sql.candidates.store import (
    CANDIDATE_BUILDER_VERSION,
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
from brutal_sql.candidates.value_slot_candidates import (
    searchable_variants,
    value_slot_candidate_count,
    value_slot_candidates,
)

__all__ = [
    "Caps",
    "PlannedTree",
    "candidate_trees",
    "plain_candidate_count",
    "plan_candidates",
    "candidate_trees_of",
    "plan_trees",
    "SearchablePlan",
    "plan_searchable_candidates",
    "value_slot_trees",
    "Candidate",
    "CandidateError",
    "aggregation_candidate",
    "aggregation_output_columns",
    "build_candidates",
    "plain_candidates",
    "CandidateCheck",
    "SentenceCollision",
    "check_candidates",
    "describe_check",
    "drop_duplicate_candidates",
    "find_sentence_collisions",
    "ZERO_FILLED_SUFFIX",
    "is_zero_filled",
    "mark_zero_filled",
    "plain_output_columns",
    "unmarked_column",
    "RecursiveCandidate",
    "fill_recursive_candidate",
    "recursive_candidate",
    "recursive_candidates",
    "recursive_search_candidates",
    "searchable_recursive_candidate",
    "fill_candidate",
    "value_slot_candidate_count",
    "value_slot_candidates",
    "searchable_variants",
    "CANDIDATE_BUILDER_VERSION",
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
