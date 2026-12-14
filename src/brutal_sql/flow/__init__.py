"""Flows that fetch a database schema and turn it into an entity graph."""

from brutal_sql.flow.aggregation_report import (
    AggregationCountRow,
    count_aggregation_shapes,
    format_aggregation_counts,
)
from brutal_sql.flow.aggregation_shapes import (
    NamedShape,
    generate_aggregation_shapes,
    tree_key_text,
)
from brutal_sql.flow.annotated_graph import build_annotated_graph
from brutal_sql.flow.derived_report import (
    DerivedCountReport,
    DerivedCountRow,
    count_derived_candidates,
    format_derived_counts,
)
from brutal_sql.flow.fetch_schema_graph import count_edges, fetch_schema_graph
from brutal_sql.flow.join_report import (
    JoinCountRow,
    count_join_trees,
    format_join_counts,
)
from brutal_sql.flow.join_trees import find_all_join_trees, find_all_join_variants
from brutal_sql.flow.schema_aggregation_shapes import (
    CandidateLimitError,
    check_candidate_limit,
    generate_schema_aggregation_shapes,
)
from brutal_sql.flow.schema_to_graph import (
    BACKWARD_VERB,
    FORWARD_VERB,
    add_foreign_key_edges,
    build_entity_node,
    convert_tables_to_graph,
    readable_name_for,
)
from brutal_sql.flow.size_estimate import (
    MAX_CANDIDATES,
    SizeEstimateRow,
    estimate_candidates,
    shape_bound,
)

__all__ = [
    "AggregationCountRow",
    "count_aggregation_shapes",
    "format_aggregation_counts",
    "DerivedCountReport",
    "DerivedCountRow",
    "count_derived_candidates",
    "format_derived_counts",
    "CandidateLimitError",
    "check_candidate_limit",
    "MAX_CANDIDATES",
    "SizeEstimateRow",
    "estimate_candidates",
    "generate_schema_aggregation_shapes",
    "shape_bound",
    "BACKWARD_VERB",
    "FORWARD_VERB",
    "JoinCountRow",
    "NamedShape",
    "add_foreign_key_edges",
    "build_annotated_graph",
    "build_entity_node",
    "convert_tables_to_graph",
    "count_edges",
    "count_join_trees",
    "fetch_schema_graph",
    "find_all_join_trees",
    "find_all_join_variants",
    "format_join_counts",
    "generate_aggregation_shapes",
    "readable_name_for",
    "tree_key_text",
]
