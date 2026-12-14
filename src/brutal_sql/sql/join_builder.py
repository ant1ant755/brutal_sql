"""Turn a JoinTree into a SELECT that runs on Postgres.

The SQL selects every column of every table as alias.column, starts FROM the
root and adds one JOIN ... ON ... (or LEFT JOIN for a LEFT edge) per edge,
walking outward from the root, so the kept side of a LEFT join is always
written first. A wrapped edge writes its child's whole branch in brackets:
LEFT JOIN (orders JOIN order_items ON ...) ON ... An ANTI edge keeps the
parent rows with no match: WHERE NOT EXISTS (SELECT 1 FROM child JOIN its
branch ... WHERE ...); a SEMI edge keeps the parent rows with at least one
match, each once: WHERE EXISTS (...). The child's whole branch lives in the
subquery and its columns are left out of the SELECT. Extra conditions can be
ANDed inside a SEMI edge's EXISTS (exists_conditions; value slots use it).
Every table is schema-qualified and aliased by its graph name; a mirror table
becomes a derived table holding only the referenced rows of its physical
table, and a derived node becomes a subquery that rebuilds its keyed summary
(derived_select.py), its AGG markers numbered apart across the tree
(slot_numbers.py). A derived node joined with LEFT has its COUNT column
selected as COALESCE(..., 0) (zero_fill.py). Identifiers are always
double-quoted. The same tree always gives the same text.
"""

from collections import deque
from collections.abc import Mapping, Sequence

from brutal_sql.graph import (
    EntityNode,
    Graph,
    JoinTree,
    JoinType,
    MirrorSource,
    RowFilter,
    TableColumn,
    TreeEdge,
    edges_below,
    edges_outward,
    output_tables,
)
from brutal_sql.sql.derived_select import build_derived_select
from brutal_sql.sql.identifiers import SqlBuildError, quote_identifier
from brutal_sql.sql.slot_numbers import number_derived_slots
from brutal_sql.sql.zero_fill import select_expression, zero_fill_guards

__all__ = ["SqlBuildError", "build_from_lines", "build_join_sql", "quote_identifier"]

JOIN_KEYWORDS = {JoinType.INNER: "JOIN", JoinType.LEFT: "LEFT JOIN"}
FILTER_KEYWORDS = {JoinType.ANTI: "NOT EXISTS", JoinType.SEMI: "EXISTS"}


ExistsConditions = Mapping[str, Sequence[str]]


def build_join_sql(
    graph: Graph, tree: JoinTree, *, exists_conditions: ExistsConditions | None = None
) -> str:
    """Return the SELECT for a join tree of graph (INNER, LEFT, ANTI, SEMI edges).

    exists_conditions adds conditions inside a SEMI edge's EXISTS subquery,
    keyed by the edge's child table (see build_from_lines).

    The tree is checked against the graph first, so an edge that is not in the
    graph raises JoinTreeError before any SQL is built. Raises SqlBuildError
    for a mirror with an unsupported row filter, a wrapped edge to a leaf, an
    ANTI or SEMI edge inside a bracketed branch, or an ANTI or SEMI edge with
    another ANTI or SEMI edge below it.
    """
    from_lines = build_from_lines(graph, tree, exists_conditions=exists_conditions)
    return "\n".join([_select_list(graph, tree), *from_lines])


def build_from_lines(
    graph: Graph,
    tree: JoinTree,
    *,
    exists_conditions: ExistsConditions | None = None,
    first_slot: int = 1,
) -> list[str]:
    """Return the FROM, JOIN and WHERE (NOT) EXISTS lines of a join tree's SELECT.

    exists_conditions maps the child table of an outer SEMI edge to extra
    SQL conditions, each ANDed after the join condition inside its EXISTS.
    They are trusted SQL written verbatim: build them from quoted identifiers
    and slot markers only, never from user text (values go in as bound
    parameters, see value_slot_sql.py). The derived nodes' {aggN} markers
    are numbered apart from first_slot on (slot_numbers.py).
    Checks the tree against the graph first and raises as build_join_sql
    does; raises SqlBuildError if exists_conditions names any other table.
    """
    if not isinstance(tree, JoinTree):
        raise SqlBuildError(f"not a JoinTree: {tree!r}")
    JoinTree(tree.root, tree.tables, tree.edges, graph=graph)
    extra = _checked_exists_conditions(tree, exists_conditions or {})
    lines = [
        f"FROM {_source(graph, tree.root)}",
        *_join_clauses(graph, tree, tree.root),
    ]
    conditions = [
        _subquery(graph, tree, edge, extra.get(edge.child_table, ()))
        for edge in _filter_edges(tree)
    ]
    if conditions:
        lines.append("WHERE " + " AND ".join(conditions))
    return number_derived_slots(graph, tree, lines, first_slot)


def _filter_edges(tree: JoinTree) -> list[TreeEdge]:
    """Return the ANTI and SEMI edges whose parent is in the outer query."""
    outer = set(output_tables(tree))
    return [
        edge
        for edge in edges_outward(tree)
        if edge.join_type in FILTER_KEYWORDS and edge.parent_table in outer
    ]


def _checked_exists_conditions(
    tree: JoinTree, exists_conditions: ExistsConditions
) -> ExistsConditions:
    """Return exists_conditions; raise unless each key is an outer SEMI child."""
    semi_children = {
        edge.child_table
        for edge in _filter_edges(tree)
        if edge.join_type is JoinType.SEMI
    }
    for table in exists_conditions:
        if table not in semi_children:
            raise SqlBuildError(
                f"{table!r} is not the child of a SEMI edge in the outer query"
            )
    return exists_conditions


def _subquery(
    graph: Graph, tree: JoinTree, edge: TreeEdge, extra: Sequence[str] = ()
) -> str:
    """Return [NOT] EXISTS (SELECT 1 FROM child [JOIN branch...] WHERE condition).

    ANTI gives NOT EXISTS, SEMI gives EXISTS. The child's whole branch is
    joined inside the subquery, so nothing below it is joined in the outer
    query; EXISTS also keeps each parent row once. NOT EXISTS, never NOT IN:
    one NULL in a NOT IN list makes it match nothing. Each extra condition is
    ANDed after the join condition. Raises SqlBuildError for
    an edge inside a bracketed LEFT branch or a filter edge inside the branch.
    """
    kind = edge.join_type.name
    if _inside_wrapped_branch(tree, edge):
        raise SqlBuildError(
            f"{kind} edge {edge.edge_id!r} sits inside a bracketed branch, which "
            "is not supported"
        )
    for below in edges_below(tree, edge):
        if below.join_type in FILTER_KEYWORDS:
            article = "an" if below.join_type is JoinType.ANTI else "a"
            raise SqlBuildError(
                f"{kind} edge {edge.edge_id!r} has {article} "
                f"{below.join_type.name} edge below it"
            )
    branch = _join_clauses(graph, tree, edge.child_table)
    source = " ".join([_source(graph, edge.child_table), *branch])
    keyword = FILTER_KEYWORDS[edge.join_type]
    condition = " AND ".join([_join_condition(graph, edge), *extra])
    return f"{keyword} (SELECT 1 FROM {source} WHERE {condition})"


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
            if edge.parent_table != parent or edge.join_type in FILTER_KEYWORDS:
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


def _select_list(graph: Graph, tree: JoinTree) -> str:
    """Return SELECT with every column of every output table as alias.column.

    A derived node's COUNT joined with LEFT reads COALESCE(..., 0) (zero_fill.py).
    """
    zero_filled = zero_fill_guards(graph, tree)
    columns = [
        select_expression(TableColumn(table, attribute.name), zero_filled)
        for table in output_tables(tree)
        for attribute in graph.get_node(table).attributes
    ]
    return "SELECT " + ", ".join(columns)


def _source(graph: Graph, table: str) -> str:
    """Return the FROM/JOIN source of a table: schema-qualified, aliased."""
    node: EntityNode = graph.get_node(table)
    alias = quote_identifier(table)
    if node.mirror_of is not None:
        return f"({_mirror_select(graph.schema_name, node.mirror_of)}) AS {alias}"
    if node.derived_from is not None:
        derived = build_derived_select(graph.schema_name, node.derived_from)
        return f"({derived}) AS {alias}"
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
