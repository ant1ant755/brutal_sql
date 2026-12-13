"""Build every candidate of a schema: plain join and aggregation candidates.

For each join tree of 1 to max_tables tables (M1, see candidate_trees), in a
stable order:

* plain join candidates: each sentence of the tree (one per subject, M3.03)
  times each attribute variant (M3.05). The variant picks the columns the
  SQL selects; the tree and its joins are the same for every subject. A
  derived node's COUNT joined with LEFT is marked zero-filled in
  output_columns (output_columns.py);
* derived nodes (M4) are built only when graph is extended with them
  (generate_derived_nodes); the base graph gives the same candidates as
  before. Their sentences come from sentences/derived.py;
* aggregation candidates: each aggregation shape of the tree (M2.07) with
  its sentence (M3.06) and SQL template (M2.08). No attribute variants: the
  columns of an aggregation are its group columns and aggregates.

Before any candidate is built, the run is counted exactly (see
candidate_count.py: plain candidates from the graph, shapes generated tree by
tree) and the build stops with CandidateLimitError as soon as the count is
over max_candidates. So the result never has more than max_candidates
candidates, and a run that fits is never refused.

Ids are made from the tree's canonical key text, so they do not depend on
the order trees are found in:

* plain: ``<tree key>/v<n>/r:<subject>``
* aggregation: ``<tree key>/g<n>/r:<root>`` (``<tree key>/g<n>`` is the shape id)
"""

from brutal_sql.candidates.candidate_count import Caps, plan_candidates
from brutal_sql.candidates.model import Candidate, CandidateError
from brutal_sql.candidates.output_columns import plain_output_columns
from brutal_sql.flow.aggregation_shapes import NamedShape, tree_key_text
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.graph import (
    AggregationShape,
    CountItem,
    Graph,
    JoinTree,
    reroot_tree,
)
from brutal_sql.graph.group_by_sets import require_cap
from brutal_sql.sentences import (
    aggregation_sentence,
    attribute_variants,
    sentence_subjects,
    skeleton_sentence,
)
from brutal_sql.sql import build_aggregation_sql, build_join_sql_for_columns

VARIANT_PREFIX = "_v"
"""attribute_variants numbers its variants _v0, _v1...; ids use v0, v1..."""


def build_candidates(
    graph: Graph,
    max_tables: int,
    max_attrs: int,
    max_groupby: int,
    max_aggs: int,
    max_candidates: int = MAX_CANDIDATES,
) -> list[Candidate]:
    """Return every candidate of graph: per tree, plain then aggregation ones.

    graph is the annotated graph (verbs, table types, column roles). Never
    returns more than max_candidates candidates. Raises CandidateError if
    graph is not a Graph; GraphError for a max_tables that is not a positive
    integer, a cap that is not an integer of at least 0, or a bad
    max_candidates; CandidateLimitError, before any candidate is built, when
    the exact count is over max_candidates; and the sentence and SQL errors
    (e.g. SkeletonSentenceError for an edge with a placeholder verb).
    """
    if not isinstance(graph, Graph):
        raise CandidateError(f"not a Graph: {graph!r}")
    caps = Caps(max_tables, max_attrs, max_groupby, max_aggs, max_candidates)
    candidates = []
    for planned in plan_candidates(graph, caps):
        candidates.extend(plain_candidates(graph, planned.tree, max_attrs))
        candidates.extend(
            aggregation_candidate(graph, named) for named in planned.shapes
        )
    return candidates


def plain_candidates(graph: Graph, tree: JoinTree, max_attrs: int) -> list[Candidate]:
    """Return the tree's plain join candidates: each subject x each variant.

    Subjects come in tree_sentences order, variants in attribute_variants
    order. max_attrs is checked here too (build_candidates checks it first),
    so the function is safe to call on its own. Raises GraphError for a bad
    max_attrs, and the sentence and SQL errors for a tree that cannot be read
    or built.
    """
    require_cap(max_attrs, "max_attrs")
    tree_key = tree_key_text(tree)
    candidates = []
    for subject in sentence_subjects(graph, tree):
        sentence = skeleton_sentence(graph, _walked_from(graph, tree, subject))
        for variant in attribute_variants(graph, tree, sentence, max_attrs):
            number = variant.variant_id.removeprefix(VARIANT_PREFIX)
            candidate_id = f"{tree_key}/v{number}/r:{subject}"
            sql = build_join_sql_for_columns(graph, tree, variant.columns)
            columns = plain_output_columns(graph, tree, variant.columns)
            candidates.append(
                Candidate(
                    candidate_id, variant.sentence, sql, (), tree_key, "", columns
                )
            )
    return candidates


def aggregation_candidate(graph: Graph, named: NamedShape) -> Candidate:
    """Return the candidate for one named aggregation shape.

    Raises CandidateError if named is not a NamedShape, and the sentence and
    SQL errors for a shape that cannot be read or built.
    """
    if not isinstance(named, NamedShape):
        raise CandidateError(f"not a NamedShape: {named!r}")
    shape = named.shape
    tree_key = tree_key_text(shape.tree)
    return Candidate(
        candidate_id=f"{named.shape_id}/r:{shape.tree.root}",
        sentence=aggregation_sentence(graph, shape),
        sql_template=build_aggregation_sql(graph, shape),
        slots=tuple(slot.slot_id for slot in shape.agg_slots),
        tree_key=tree_key,
        shape_id=named.shape_id,
        output_columns=aggregation_output_columns(shape),
    )


def aggregation_output_columns(shape: AggregationShape) -> tuple[str, ...]:
    """Return the SELECT's column names: groups, then slots, then counts.

    Group columns read "table.column"; slots and counts read as their SQL
    aliases ("agg1", "count_orders", "count_orders_rows").
    """
    return (
        *(str(column) for column in shape.group_columns),
        *(slot.slot_id for slot in shape.agg_slots),
        *(_count_alias(item) for item in shape.count_items),
    )


def _count_alias(item: CountItem) -> str:
    """Return the alias the SQL gives a count: count_<table>[_rows]."""
    suffix = "_rows" if item.counts_rows else ""
    return f"count_{item.table}{suffix}"


def _walked_from(graph: Graph, tree: JoinTree, subject: str) -> JoinTree:
    """Return tree as walked from subject: itself, or re-rooted at subject."""
    if subject == tree.root:
        return tree
    return reroot_tree(graph, tree, subject)
