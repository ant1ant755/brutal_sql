"""The overall value a column is compared with, and its allowlists (M5.09).

    total_amount, AVG -> (SELECT AVG("overall"."total_amount")
                          FROM "joins_shop"."orders" AS "overall")

The subquery reads the column's own table only: no joins, so the overall
value is not changed by the rows a candidate's joins repeat, and no filters.
It is built from the graph (schema, table and column names, each quoted)
with an alias of its own, so it never refers to the outer row.

Only these (comparison, function) pairs are ever written, both taken from
the constants here, never from a hint's text:

    ">" AVG   above average          "=" MAX   the highest
    "<" AVG   below average          "=" MIN   the lowest

"> MAX" and "< MIN" never match a row; "< MAX" and "> MIN" mean "all but
the top", which no hint asks for; SUM or COUNT over the whole table is not
a value a single row is compared with.
"""

from types import MappingProxyType

from brutal_sql.graph import EntityNode, Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.sql.identifiers import quote_identifier

COMPARE_OVERALL = "compare_overall"
AVERAGE, HIGHEST, LOWEST = "AVG", "MAX", "MIN"
FUNCTIONS = (AVERAGE, HIGHEST, LOWEST)
ALLOWED_PAIRS = ((">", AVERAGE), ("<", AVERAGE), ("=", HIGHEST), ("=", LOWEST))
"""The only (comparison, function) pairs that ever reach the SQL."""
EXTREMES = {"DESC": HIGHEST, "ASC": LOWEST}
OVERALL_ALIAS = '"overall"'


def allowed_pair(comparison: object, function: object) -> tuple[str, str] | None:
    """Return the allowlisted (comparison, function) pair, or None if not allowed.

    A missing function (None) means AVG; a missing comparison means "=" for
    MAX and MIN. Anything that is not an allowed pair of strings gives None.
    """
    function = AVERAGE if function is None else function
    if comparison is None and function in (HIGHEST, LOWEST):
        comparison = "="
    if type(comparison) is not str or type(function) is not str:
        return None
    return next(
        (pair for pair in ALLOWED_PAIRS if pair == (comparison, function)), None
    )


def comparable_node(graph: Graph, item: OutputItem) -> EntityNode | None:
    """Return the physical table node of item's column, or None.

    A mirror or derived node has no table of its own to compute an overall
    value from, so it gives None, as does a table the graph does not have.
    """
    node = next((n for n in graph.nodes if n.name == item.column.table), None)
    if node is None or node.mirror_of is not None or node.derived_from is not None:
        return None
    return node


def overall_subquery(graph: Graph, node: EntityNode, column: str, function: str) -> str:
    """Return the one-line scalar subquery of function over node's column.

    function must be AVG, MAX or MIN; it is looked up in the allowlist, so
    only its constant reaches the SQL. Raises OperatorError for any other.
    """
    if type(function) is not str or function not in FUNCTIONS:
        raise OperatorError(f"function must be one of {FUNCTIONS}")
    written = FUNCTIONS[FUNCTIONS.index(function)]
    table = f"{quote_identifier(graph.schema_name)}.{quote_identifier(node.name)}"
    value = f"{OVERALL_ALIAS}.{quote_identifier(column)}"
    return f"(SELECT {written}({value}) FROM {table} AS {OVERALL_ALIAS})"


def extreme_hint(hint: object) -> Hint | None:
    """Return a compare_overall hint for a one-winner order_limit hint.

    "the highest total amount" (order_limit DESC, n 1 or missing) gives
    "=" MAX, and "the lowest" gives "=" MIN, with the same words. Any other
    hint, or n above 1, gives None. The hint rules stay as they are.
    """
    if not isinstance(hint, Hint) or hint.operator != "order_limit":
        return None
    n = hint.parameters.get("n", 1)
    direction = hint.parameters.get("direction")
    if type(n) is not int or n != 1 or type(direction) is not str:
        return None
    function = EXTREMES.get(direction)
    if function is None:
        return None
    parameters = MappingProxyType({"comparison": "=", "function": function})
    return Hint(COMPARE_OVERALL, parameters, hint.words, hint.rule)
