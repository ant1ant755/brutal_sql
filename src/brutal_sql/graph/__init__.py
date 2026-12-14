"""Graph ontology of a database schema: entities, attributes and join edges."""

from brutal_sql.graph.agg_slots import agg_slot_sets, measure_columns
from brutal_sql.graph.aggregation_serialization import (
    AGGREGATION_FORMAT_VERSION,
    aggregation_shapes_from_json,
    aggregation_shapes_to_json,
)
from brutal_sql.graph.aggregation_shape import (
    AggregationShape,
    AggregationShapeError,
    AggSlot,
    CountItem,
    TableColumn,
)
from brutal_sql.graph.annotation_apply import apply_annotations
from brutal_sql.graph.annotations import (
    TODO_MARKER,
    AnnotationError,
    annotations_from_json,
    annotations_to_json,
    draft_annotations,
)
from brutal_sql.graph.count_items import (
    aggregate_item_sets,
    count_item_sets,
    count_items,
)
from brutal_sql.graph.derived_contradiction import contradicts_its_source
from brutal_sql.graph.derived_edges import (
    add_derived_node_edges,
    derived_edge_id,
    derived_key_target,
)
from brutal_sql.graph.derived_key import (
    derived_canonical_key,
    filtering_derived_nodes,
    repeats_its_source,
    source_edge_id,
    unique_derived_trees,
)
from brutal_sql.graph.derived_node import build_derived_node, require_derived_source
from brutal_sql.graph.derived_nodes import (
    DEFAULT_MAX_DERIVED_NODES,
    derived_node_sources,
    generate_derived_nodes,
)
from brutal_sql.graph.derived_source import DerivedSource
from brutal_sql.graph.derived_tree_caps import (
    DEFAULT_MAX_DERIVED_PER_TREE,
    derived_nodes_in,
    has_derived_node,
    is_within_derived_caps,
    require_max_derived_per_tree,
)
from brutal_sql.graph.entity import (
    ColumnRole,
    Edge,
    EdgeType,
    EntityAttribute,
    EntityNode,
    TableType,
)
from brutal_sql.graph.errors import (
    AttributeNotFoundError,
    DuplicateEdgeError,
    DuplicateNodeError,
    EdgeNotFoundError,
    GraphError,
    NodeNotFoundError,
)
from brutal_sql.graph.fan_out import (
    fan_out_safe_item_sets,
    referenced_table,
    repeated_tables,
)
from brutal_sql.graph.group_by_sets import eligible_group_columns, group_by_sets
from brutal_sql.graph.join_combinations import generate_join_variants
from brutal_sql.graph.join_key import CanonicalKey, canonical_key, unique_join_trees
from brutal_sql.graph.join_rules import is_outer_eligible, is_tree_edge_outer_eligible
from brutal_sql.graph.join_subsets import find_connected_table_sets
from brutal_sql.graph.join_tree import (
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    physical_table_for,
)
from brutal_sql.graph.join_tree_serialization import (
    join_trees_from_json,
    join_trees_to_json,
)
from brutal_sql.graph.join_variants import (
    edges_below,
    generate_anti_variants,
    generate_left_variants,
    generate_semi_variants,
    reroot_tree,
)
from brutal_sql.graph.mirror import MirrorSource, RecursiveDirection, RowFilter
from brutal_sql.graph.ontology_validator import (
    PLACEHOLDER_VERBS,
    OntologyError,
    find_ontology_problems,
    validate_ontology,
)
from brutal_sql.graph.output_tables import edges_outward, output_tables
from brutal_sql.graph.schema_graph import Graph, JoinStep
from brutal_sql.graph.serialization import (
    graph_from_dict,
    graph_from_json,
    graph_to_dict,
    graph_to_json,
)
from brutal_sql.graph.spanning_trees import (
    ForeignKeyLink,
    find_spanning_trees,
    foreign_keys_within,
)
from brutal_sql.graph.value_filters import (
    ValueSlotVariant,
    generate_value_slot_variants,
    semi_edges_to_derived_nodes,
    value_slot_columns,
    value_slot_variants,
)
from brutal_sql.graph.value_slot import (
    OPERATORS,
    ValueSlot,
    ValueSlotError,
    ValueType,
    is_value_of,
)

__all__ = [
    "AGGREGATION_FORMAT_VERSION",
    "aggregation_shapes_from_json",
    "aggregation_shapes_to_json",
    "aggregate_item_sets",
    "count_item_sets",
    "count_items",
    "DerivedSource",
    "add_derived_node_edges",
    "DEFAULT_MAX_DERIVED_PER_TREE",
    "derived_nodes_in",
    "has_derived_node",
    "is_within_derived_caps",
    "require_max_derived_per_tree",
    "build_derived_node",
    "derived_edge_id",
    "derived_key_target",
    "derived_canonical_key",
    "filtering_derived_nodes",
    "repeats_its_source",
    "contradicts_its_source",
    "source_edge_id",
    "unique_derived_trees",
    "DEFAULT_MAX_DERIVED_NODES",
    "derived_node_sources",
    "generate_derived_nodes",
    "require_derived_source",
    "fan_out_safe_item_sets",
    "referenced_table",
    "repeated_tables",
    "agg_slot_sets",
    "measure_columns",
    "eligible_group_columns",
    "group_by_sets",
    "AggSlot",
    "AggregationShape",
    "AggregationShapeError",
    "CountItem",
    "TableColumn",
    "CanonicalKey",
    "canonical_key",
    "unique_join_trees",
    "edges_outward",
    "output_tables",
    "AnnotationError",
    "AttributeNotFoundError",
    "DuplicateEdgeError",
    "DuplicateNodeError",
    "Edge",
    "EdgeNotFoundError",
    "EdgeType",
    "EntityAttribute",
    "EntityNode",
    "ForeignKeyLink",
    "Graph",
    "GraphError",
    "JoinStep",
    "JoinTree",
    "JoinTreeError",
    "JoinType",
    "MirrorSource",
    "RecursiveDirection",
    "NodeNotFoundError",
    "OntologyError",
    "PLACEHOLDER_VERBS",
    "RowFilter",
    "TODO_MARKER",
    "TableType",
    "ColumnRole",
    "TreeEdge",
    "annotations_from_json",
    "annotations_to_json",
    "apply_annotations",
    "draft_annotations",
    "edges_below",
    "find_connected_table_sets",
    "find_ontology_problems",
    "find_spanning_trees",
    "foreign_keys_within",
    "graph_from_dict",
    "graph_from_json",
    "graph_to_dict",
    "generate_anti_variants",
    "generate_join_variants",
    "generate_semi_variants",
    "generate_left_variants",
    "graph_to_json",
    "is_outer_eligible",
    "is_tree_edge_outer_eligible",
    "join_trees_from_json",
    "join_trees_to_json",
    "physical_table_for",
    "reroot_tree",
    "validate_ontology",
    "OPERATORS",
    "ValueSlot",
    "ValueSlotError",
    "ValueSlotVariant",
    "ValueType",
    "generate_value_slot_variants",
    "is_value_of",
    "semi_edges_to_derived_nodes",
    "value_slot_columns",
    "value_slot_variants",
]
