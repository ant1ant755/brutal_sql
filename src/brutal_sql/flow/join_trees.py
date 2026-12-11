"""Every join tree of a schema graph, from one table up to max_tables.

find_all_join_trees lists the all-INNER trees; find_all_join_variants adds
every join type combination and keeps one tree per distinct query.

On a graph extended with derived nodes (generate_derived_nodes) the derived
nodes are used like tables, within the caps of derived_tree_caps: at most
max_derived_per_tree per tree, never two from the same source table, never
one on its own. On a graph without derived nodes the caps change nothing.
"""

from brutal_sql.graph import (
    DEFAULT_MAX_DERIVED_PER_TREE,
    Graph,
    JoinTree,
    find_connected_table_sets,
    find_spanning_trees,
    generate_join_variants,
    is_within_derived_caps,
    require_max_derived_per_tree,
    unique_join_trees,
)


def find_all_join_trees(
    graph: Graph,
    max_tables: int,
    *,
    max_derived_per_tree: int = DEFAULT_MAX_DERIVED_PER_TREE,
) -> list[JoinTree]:
    """Return every all-INNER join tree of 1 to max_tables tables.

    A one-table set gives one tree with no edges. Trees come in the order of
    their table sets (by size, then names), then in spanning-tree order.
    Table sets that break a derived node cap are skipped before any spanning
    tree is built. Raises GraphError for a max_tables that is not a positive
    integer or a max_derived_per_tree that is not an integer of at least 0.
    """
    require_max_derived_per_tree(max_derived_per_tree)
    trees: list[JoinTree] = []
    for tables in find_connected_table_sets(graph, max_tables):
        if is_within_derived_caps(graph, tables, max_derived_per_tree):
            trees.extend(find_spanning_trees(graph, tables))
    return trees


def find_all_join_variants(
    graph: Graph,
    max_tables: int,
    *,
    max_derived_per_tree: int = DEFAULT_MAX_DERIVED_PER_TREE,
) -> list[JoinTree]:
    """Return one join tree per distinct query of 1 to max_tables tables.

    Every all-INNER tree is expanded with generate_join_variants (every root,
    every allowed join type combination), then trees giving the same query
    are merged by canonical key, keeping the first. The order is stable: table
    sets by size then names, then spanning-tree order, then root order.
    Raises GraphError for a max_tables that is not a positive integer or a
    max_derived_per_tree that is not an integer of at least 0.
    """
    trees = find_all_join_trees(
        graph, max_tables, max_derived_per_tree=max_derived_per_tree
    )
    variants = (
        variant for tree in trees for variant in generate_join_variants(graph, tree)
    )
    return unique_join_trees(variants)
