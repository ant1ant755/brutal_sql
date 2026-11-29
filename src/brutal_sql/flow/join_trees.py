"""Every join tree of a schema graph, from one table up to max_tables.

find_all_join_trees lists the all-INNER trees; find_all_join_variants adds
every join type combination and keeps one tree per distinct query.
"""

from brutal_sql.graph import (
    Graph,
    JoinTree,
    find_connected_table_sets,
    find_spanning_trees,
    generate_join_variants,
    unique_join_trees,
)


def find_all_join_trees(graph: Graph, max_tables: int) -> list[JoinTree]:
    """Return every all-INNER join tree of 1 to max_tables tables.

    A one-table set gives one tree with no edges. Trees come in the order of
    their table sets (by size, then names), then in spanning-tree order.
    Raises GraphError for a max_tables that is not a positive integer.
    """
    trees: list[JoinTree] = []
    for tables in find_connected_table_sets(graph, max_tables):
        trees.extend(find_spanning_trees(graph, tables))
    return trees


def find_all_join_variants(graph: Graph, max_tables: int) -> list[JoinTree]:
    """Return one join tree per distinct query of 1 to max_tables tables.

    Every all-INNER tree is expanded with generate_join_variants (every root,
    every allowed join type combination), then trees giving the same query
    are merged by canonical key, keeping the first. The order is stable: table
    sets by size then names, then spanning-tree order, then root order.
    Raises GraphError for a max_tables that is not a positive integer.
    """
    variants = (
        variant
        for tree in find_all_join_trees(graph, max_tables)
        for variant in generate_join_variants(graph, tree)
    )
    return unique_join_trees(variants)
