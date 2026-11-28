"""Turn a JoinTree with INNER and LEFT edges into a SELECT that runs on Postgres.

The SQL selects every column of every table as alias.column, starts FROM the
root and adds one JOIN ... ON ... (or LEFT JOIN for a LEFT edge) per edge,
walking outward from the root, so the kept side of a LEFT join is always
written first. A wrapped edge writes its child's whole branch in brackets:
LEFT JOIN (orders JOIN order_items ON ...) ON ... An ANTI edge keeps the
parent rows with no match: WHERE NOT EXISTS (SELECT 1 FROM child JOIN its
branch ... WHERE ...); the child's whole branch lives in the subquery and its
columns are left out of the SELECT.
Every table is schema-qualified and aliased by its graph name; a mirror table
becomes a derived table holding only the referenced rows of its physical
table. Identifiers are always double-quoted. The same tree always gives the
same text.
"""

from collections import deque

from brutal_sql.graph import (
    EntityNode,
    Graph,
    JoinTree,
    JoinType,
    MirrorSource,
    RowFilter,
    TreeEdge,
    edges_below,
)

JOIN_KEYWORDS = {JoinType.INNER: "JOIN", JoinType.LEFT: "LEFT JOIN"}
SUPPORTED_JOIN_TYPES = {*JOIN_KEYWORDS, JoinType.ANTI}


class SqlBuildError(ValueError):
    """Raised when a join tree cannot be turned into SQL."""


def quote_identifier(name: str) -> str:
    """Return name as a double-quoted SQL identifier, doubling inner quotes."""
    if not isinstance(name, str) or not name:
        raise SqlBuildError(f"identifier must be a non-empty string, got {name!r}")
    return '"' + name.replace('"', '""') + '"'


def build_join_sql(graph: Graph, tree: JoinTree) -> str:
    """Return the SELECT for a join tree of graph with INNER, LEFT and ANTI edges.

    The tree is checked against the graph first, so an edge that is not in the
    graph raises JoinTreeError before any SQL is built. Raises SqlBuildError
    for another join type, a mirror with an unsupported row filter, a wrapped
    edge to a leaf, an ANTI edge inside a bracketed branch, or an ANTI edge
    with another ANTI edge below it.
    """
    if not isinstance(tree, JoinTree):
        raise SqlBuildError(f"not a JoinTree: {tree!r}")
    JoinTree(tree.root, tree.tables, tree.edges, graph=graph)
    for edge in _edges_outward(tree):
        if edge.join_type not in SUPPORTED_JOIN_TYPES:
            raise SqlBuildError(
                f"edge {edge.edge_id!r} is {edge.join_type}, which is not supported "
                "yet; only INNER, LEFT and ANTI are"
            )
    lines = [
        _select_list(graph, _outer_tables(tree)),
        f"FROM {_source(graph, tree.root)}",
        *_join_clauses(graph, tree, tree.root),
    ]
    conditions = [_not_exists(graph, tree, edge) for edge in _anti_edges(tree)]
    if conditions:
        lines.append("WHERE " + " AND ".join(conditions))
    return "\n".join(lines)


def _outer_tables(tree: JoinTree) -> list[str]:
    """Return the root, then every table reached without crossing an ANTI edge.

    Tables under an ANTI edge live only inside its NOT EXISTS subquery, so
    their columns cannot be selected.
    """
    tables = [tree.root]
    for edge in _edges_outward(tree):
        if edge.join_type is not JoinType.ANTI and edge.parent_table in tables:
            tables.append(edge.child_table)
    return tables


def _anti_edges(tree: JoinTree) -> list[TreeEdge]:
    """Return the ANTI edges whose parent is in the outer query."""
    outer = set(_outer_tables(tree))
    return [
        edge
        for edge in _edges_outward(tree)
        if edge.join_type is JoinType.ANTI and edge.parent_table in outer
    ]


def _not_exists(graph: Graph, tree: JoinTree, edge: TreeEdge) -> str:
    """Return NOT EXISTS (SELECT 1 FROM child [JOIN branch...] WHERE condition).

    The ANTI child's whole branch is joined inside the subquery, so nothing
    below it is joined in the outer query. NOT EXISTS, never NOT IN: one NULL
    in a NOT IN list makes it match nothing. Raises SqlBuildError for an ANTI
    edge inside a bracketed LEFT branch or an ANTI edge inside the branch.
    """
    if _inside_wrapped_branch(tree, edge):
        raise SqlBuildError(
            f"ANTI edge {edge.edge_id!r} sits inside a bracketed branch, which is "
            "not supported"
        )
    branch = _join_clauses(graph, tree, edge.child_table)
    if any(e.join_type is JoinType.ANTI for e in edges_below(tree, edge)):
        raise SqlBuildError(f"ANTI edge {edge.edge_id!r} has an ANTI edge below it")
    source = " ".join([_source(graph, edge.child_table), *branch])
    return f"NOT EXISTS (SELECT 1 FROM {source} WHERE {_join_condition(graph, edge)})"


def _inside_wrapped_branch(tree: JoinTree, edge: TreeEdge) -> bool:
    """True when a wrapped edge sits above edge on the path from the root."""
    reached_by = {other.child_table: other for other in tree.edges}
    table = edge.parent_table
    while table in reached_by:
        above = reached_by[table]
        if above.wrapped:
            return True
        table = above.parent_table
    return False


def _join_clauses(graph: Graph, tree: JoinTree, start: str) -> list[str]:
    """Return the JOIN clauses of the branch below start, breadth-first.

    A wrapped edge's whole branch is written inside its brackets, so it is
    not walked again here.
    """
    clauses = []
    queue = deque([start])
    while queue:
        parent = queue.popleft()
        for edge in tree.edges:
            if edge.parent_table != parent or edge.join_type is JoinType.ANTI:
                continue
            clauses.append(_join_clause(graph, tree, edge))
            if not edge.wrapped:
                queue.append(edge.child_table)
    return clauses


def _join_clause(graph: Graph, tree: JoinTree, edge: TreeEdge) -> str:
    """Return one JOIN clause; a wrapped edge brackets its child's branch.

    Example: LEFT JOIN ("s"."orders" AS "orders" JOIN ...) ON ...
    Raises SqlBuildError for a wrapped edge whose child has no branch.
    """
    source = _source(graph, edge.child_table)
    if edge.wrapped:
        inner = _join_clauses(graph, tree, edge.child_table)
        if not inner:
            raise SqlBuildError(
                f"edge {edge.edge_id!r} is wrapped but {edge.child_table!r} "
                "has no branch to bracket"
            )
        source = "(" + " ".join([source, *inner]) + ")"
    keyword = JOIN_KEYWORDS[edge.join_type]
    return f"{keyword} {source} ON {_join_condition(graph, edge)}"


def _edges_outward(tree: JoinTree) -> list[TreeEdge]:
    """Return the tree's edges breadth-first from the root, in tree order."""
    ordered: list[TreeEdge] = []
    queue = deque([tree.root])
    while queue:
        parent = queue.popleft()
        for edge in tree.edges:
            if edge.parent_table == parent:
                ordered.append(edge)
                queue.append(edge.child_table)
    return ordered


def _select_list(graph: Graph, tables: list[str]) -> str:
    """Return SELECT with every column of every table as alias.column."""
    columns = [
        f"{quote_identifier(table)}.{quote_identifier(attribute.name)}"
        for table in tables
        for attribute in graph.get_node(table).attributes
    ]
    return "SELECT " + ", ".join(columns)


def _source(graph: Graph, table: str) -> str:
    """Return the FROM/JOIN source of a table: schema-qualified, aliased."""
    node: EntityNode = graph.get_node(table)
    alias = quote_identifier(table)
    if node.mirror_of is not None:
        return f"({_mirror_select(graph.schema_name, node.mirror_of)}) AS {alias}"
    return f"{quote_identifier(graph.schema_name)}.{alias} AS {alias}"


def _mirror_select(schema: str, source: MirrorSource) -> str:
    """Return the SELECT of a mirror's rows: physical rows that are referenced."""
    if source.row_filter is not RowFilter.ONLY_REFERENCED_ROWS:
        raise SqlBuildError(f"unsupported mirror row filter {source.row_filter!r}")
    physical = f"{quote_identifier(schema)}.{quote_identifier(source.physical_table)}"
    selected = ", ".join(
        f"m.{quote_identifier(physical_column)} AS {quote_identifier(mirror_column)}"
        for mirror_column, physical_column in source.column_mapping
    )
    return (
        f"SELECT DISTINCT {selected} FROM {physical} AS e JOIN {physical} AS m "
        f"ON e.{quote_identifier(source.referencing_column)} = "
        f"m.{quote_identifier(source.referenced_column)}"
    )


def _join_condition(graph: Graph, tree_edge: TreeEdge) -> str:
    """Return the ON condition: every column pair of the edge, joined by AND."""
    parent = graph.get_node(tree_edge.parent_table)
    matching = [
        candidate
        for candidate in parent.edges
        if candidate.edge_id == tree_edge.edge_id
        and candidate.target_table == tree_edge.child_table
    ]
    if not matching:
        raise SqlBuildError(f"edge {tree_edge.edge_id!r} is not in the graph")
    edge = matching[0]
    parent_alias = quote_identifier(tree_edge.parent_table)
    child_alias = quote_identifier(tree_edge.child_table)
    return " AND ".join(
        f"{child_alias}.{quote_identifier(child_column)} = "
        f"{parent_alias}.{quote_identifier(parent_column)}"
        for parent_column, child_column in edge.column_pairs
    )
