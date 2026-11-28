"""Detect the 16 derived-table patterns in a parsed SQL query (sqlglot AST).

Each detector takes the parsed query and returns True when the pattern's
feature is there. The rules follow the "Derived table patterns (16)" document:

1. plain joins only (no subquery, CTE, set operation or window); the fallback
2. NOT IN / NOT EXISTS subquery, EXCEPT, or LEFT JOIN ... WHERE right IS NULL
3. IN / EXISTS subquery (not negated), or INTERSECT
4. one grouped derived table joined to another table
5. two or more grouped derived tables in one FROM
6. the outer query aggregates over a grouped derived table
7. HAVING, or IN over a grouped subquery
8. LEFT JOIN with COALESCE or COUNT (keeping zero groups)
9. comparison with an uncorrelated scalar subquery
10. comparison with a correlated subquery, or a per-group window aggregate
11. ROW_NUMBER / RANK / DENSE_RANK inside a derived table
12. top-level ORDER BY ... LIMIT
13. division of two aggregates
14. UNION (outside a recursive CTE)
15. LAG / LEAD, or an aggregate window (not a ranking) with ORDER BY
16. WITH RECURSIVE
"""

from collections.abc import Callable, Iterator

from sqlglot import exp

COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE)
RANKING_FUNCTIONS = (exp.RowNumber, exp.Rank, exp.DenseRank)


def _is_negated(node: exp.Expression) -> bool:
    """True when node sits directly under NOT."""
    return isinstance(node.parent, exp.Not)


def _subquery_ins(tree: exp.Expression) -> Iterator[exp.In]:
    """Yield every `x IN (SELECT ...)`."""
    return (node for node in tree.find_all(exp.In) if node.args.get("query"))


def _cte_names(tree: exp.Expression) -> dict[str, exp.Expression]:
    """Return CTE name -> CTE body."""
    return {cte.alias_or_name: cte.this for cte in tree.find_all(exp.CTE)}


def _is_grouped(query: exp.Expression) -> bool:
    """True when query is a SELECT with GROUP BY."""
    return isinstance(query, exp.Select) and query.args.get("group") is not None


def _direct_sources(select: exp.Select) -> list[exp.Expression]:
    """Return the tables and subqueries in select's own FROM and JOINs."""
    sources = []
    for node in [select.find(exp.From), *(select.args.get("joins") or [])]:
        if node is not None and node.parent_select is select:
            sources.append(node.this)
    return sources


def _grouped_derived_sources(
    select: exp.Select, ctes: dict[str, exp.Expression]
) -> list[exp.Expression]:
    """Return select's FROM/JOIN sources that are grouped subqueries or CTEs."""
    grouped = []
    for source in _direct_sources(select):
        if isinstance(source, exp.Subquery) and _is_grouped(source.this):
            grouped.append(source)
        elif isinstance(source, exp.Table) and _is_grouped(ctes.get(source.name)):
            grouped.append(source)
    return grouped


def _aggregates(select: exp.Select) -> bool:
    """True when select groups or has an aggregate in its own select list."""
    if select.args.get("group") is not None:
        return True
    return any(
        agg.parent_select is select and not agg.find_ancestor(exp.Window)
        for item in select.expressions
        for agg in item.find_all(exp.AggFunc)
    )


def _selects_with_grouped_sources(
    tree: exp.Expression,
) -> Iterator[tuple[exp.Select, list[exp.Expression]]]:
    """Yield (select, its grouped derived sources) where there are any."""
    ctes = _cte_names(tree)
    for select in tree.find_all(exp.Select):
        grouped = _grouped_derived_sources(select, ctes)
        if grouped:
            yield select, grouped


def plain_joins_only(tree: exp.Expression) -> bool:
    """Pattern 1: no subquery, CTE, set operation or window function."""
    kinds = (exp.Subquery, exp.CTE, exp.Union, exp.Except, exp.Intersect, exp.Window)
    return tree.find(*kinds) is None


def anti_join(tree: exp.Expression) -> bool:
    """Pattern 2: NOT IN / NOT EXISTS, EXCEPT, or LEFT JOIN ... IS NULL."""
    negated = any(_is_negated(n) for n in [*_subquery_ins(tree)])
    negated = negated or any(_is_negated(n) for n in tree.find_all(exp.Exists))
    return negated or tree.find(exp.Except) is not None or _left_join_is_null(tree)


def _left_join_is_null(tree: exp.Expression) -> bool:
    """True when a LEFT JOINed table's column is tested IS NULL in WHERE."""
    for join in tree.find_all(exp.Join):
        select = join.parent_select
        where = select.args.get("where") if select else None
        if join.side != "LEFT" or where is None:
            continue
        joined = {join.this.alias_or_name, getattr(join.this, "name", "")}
        for test in where.find_all(exp.Is):
            column = test.this
            if isinstance(column, exp.Column) and not _is_negated(test):
                if column.table in joined and isinstance(test.expression, exp.Null):
                    return True
    return False


def semi_join(tree: exp.Expression) -> bool:
    """Pattern 3: IN / EXISTS over a subquery, not negated, or INTERSECT."""
    positive_in = any(not _is_negated(n) for n in _subquery_ins(tree))
    positive_exists = any(not _is_negated(n) for n in tree.find_all(exp.Exists))
    return positive_in or positive_exists or tree.find(exp.Intersect) is not None


def summary_joined_back(tree: exp.Expression) -> bool:
    """Pattern 4: one grouped derived table joined to another source."""
    return any(
        len(grouped) == 1 and len(_direct_sources(select)) > 1
        for select, grouped in _selects_with_grouped_sources(tree)
    )


def two_summaries(tree: exp.Expression) -> bool:
    """Pattern 5: two or more grouped derived tables in one FROM."""
    return any(len(g) >= 2 for _, g in _selects_with_grouped_sources(tree))


def aggregate_of_aggregate(tree: exp.Expression) -> bool:
    """Pattern 6: the outer query aggregates over a grouped derived table."""
    return any(_aggregates(s) for s, _ in _selects_with_grouped_sources(tree))


def filter_on_summary(tree: exp.Expression) -> bool:
    """Pattern 7: HAVING, or IN over a grouped subquery."""
    having = any(s.args.get("having") is not None for s in tree.find_all(exp.Select))
    return having or any(
        _is_grouped(node.args["query"].this) for node in _subquery_ins(tree)
    )


def keep_zero_groups(tree: exp.Expression) -> bool:
    """Pattern 8: a LEFT JOIN in a query that uses COALESCE or COUNT."""
    for join in tree.find_all(exp.Join):
        select = join.parent_select
        if join.side == "LEFT" and select is not None:
            if select.find(exp.Coalesce, exp.Count) is not None:
                return True
    return False


def _defined_names(query: exp.Expression) -> set[str]:
    """Return every table name and alias defined anywhere inside query."""
    names = set()
    for table in query.find_all(exp.Table):
        names.update({table.name, table.alias_or_name})
    for subquery in query.find_all(exp.Subquery):
        names.add(subquery.alias_or_name)
    return names


def is_correlated(subquery: exp.Subquery) -> bool:
    """True when subquery uses a column qualified by an outer table name."""
    defined = _defined_names(subquery.this)
    return any(
        column.table and column.table not in defined
        for column in subquery.find_all(exp.Column)
    )


def _compared_subqueries(tree: exp.Expression) -> Iterator[exp.Subquery]:
    """Yield scalar subqueries that are one side of a comparison."""
    for comparison in tree.find_all(*COMPARISONS):
        for side in (comparison.this, comparison.expression):
            if isinstance(side, exp.Subquery):
                yield side


def compare_with_global(tree: exp.Expression) -> bool:
    """Pattern 9: comparison with an uncorrelated scalar subquery."""
    return any(not is_correlated(s) for s in _compared_subqueries(tree))


def compare_with_group(tree: exp.Expression) -> bool:
    """Pattern 10: correlated scalar subquery, or per-group window aggregate."""
    if any(is_correlated(s) for s in _compared_subqueries(tree)):
        return True
    return any(
        isinstance(w.this, exp.AggFunc)
        and w.args.get("partition_by")
        and not w.args.get("order")
        for w in tree.find_all(exp.Window)
    )


def top_n_per_group(tree: exp.Expression) -> bool:
    """Pattern 11: a ranking window inside a derived table or CTE."""
    return any(
        isinstance(w.this, RANKING_FUNCTIONS)
        and w.find_ancestor(exp.Subquery, exp.CTE) is not None
        for w in tree.find_all(exp.Window)
    )


def best_overall(tree: exp.Expression) -> bool:
    """Pattern 12: ORDER BY ... LIMIT on the outermost query."""
    return tree.args.get("limit") is not None and tree.args.get("order") is not None


def ratio_of_aggregates(tree: exp.Expression) -> bool:
    """Pattern 13: a division whose two sides both contain an aggregate."""
    return any(
        division.this.find(exp.AggFunc) is not None
        and division.expression.find(exp.AggFunc) is not None
        for division in tree.find_all(exp.Div)
    )


def set_union(tree: exp.Expression) -> bool:
    """Pattern 14: UNION outside the body of a recursive CTE."""
    recursive = tree.find(exp.With)
    in_recursion = recursive is not None and recursive.args.get("recursive")
    return any(
        not (in_recursion and isinstance(union.parent, exp.CTE))
        for union in tree.find_all(exp.Union)
    )


def previous_row(tree: exp.Expression) -> bool:
    """Pattern 15: LAG / LEAD, or an aggregate window with ORDER BY."""
    if tree.find(exp.Lag, exp.Lead) is not None:
        return True
    return any(
        isinstance(w.this, exp.AggFunc)
        and not isinstance(w.this, RANKING_FUNCTIONS)
        and w.args.get("order")
        for w in tree.find_all(exp.Window)
    )


def recursive_hierarchy(tree: exp.Expression) -> bool:
    """Pattern 16: WITH RECURSIVE."""
    return any(w.args.get("recursive") for w in tree.find_all(exp.With))


DETECTORS: tuple[tuple[int, Callable[[exp.Expression], bool]], ...] = (
    (2, anti_join),
    (3, semi_join),
    (4, summary_joined_back),
    (5, two_summaries),
    (6, aggregate_of_aggregate),
    (7, filter_on_summary),
    (8, keep_zero_groups),
    (9, compare_with_global),
    (10, compare_with_group),
    (11, top_n_per_group),
    (12, best_overall),
    (13, ratio_of_aggregates),
    (14, set_union),
    (15, previous_row),
    (16, recursive_hierarchy),
)
