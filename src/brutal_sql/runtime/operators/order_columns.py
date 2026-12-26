"""Choose the output column an ordering sorts by (M5.07).

The column comes, in this order, from:

1. the hint's own sort_column, e.g. "agg1" from AGG fill's "the most"
   (ANT-97). It must be one of the candidate's output columns;
2. a measure the question names right after "by" ("first 3 orders by total
   amount"), even with date wording;
3. date wording ("latest", "earliest", "most recent", "last", "first"):
   a date column of the output, the one named nearest the hint first;
4. an aggregation candidate: the COUNT or AGG column the question names
   nearest the hint ("customer with the most orders" sorts by
   count_orders), or right after "by". An unnamed aggregate is not a
   guess, and neither is one when the question names another table or
   measure nearer the hint: on a count of customers, "the most orders"
   asks for something the candidate does not count;
5. a plain candidate: the measure column the question names nearest the
   hint ("top 3 orders by total amount"). An unnamed measure is not a
   guess either.

A single-row aggregation (no GROUP BY) has nothing to rank and gives no
column. Only output_items are considered, so the SQL is sorted by the
item's own SELECT expression, never by text from the parameters.
"""

import re
from collections.abc import Sequence

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators.agg_fill import ranks_rows
from brutal_sql.runtime.operators.select_items import OutputItem, output_items
from brutal_sql.runtime.operators.where_columns import (
    FAR,
    mention_names,
    nearest_mention,
)
from brutal_sql.runtime.operators.where_guards import (
    is_count_aggregate,
    names_a_group,
)
from brutal_sql.sentences.roles import readable_name

DATE_WORDING = re.compile(
    r"(?<!\w)(latest|earliest|most recent|newest|oldest|last|first)(?!\w)",
    re.IGNORECASE,
)


def is_date_wording(words: Sequence[MatchedWords]) -> bool:
    """Return True if the hint words speak of time ("latest", "first 3")."""
    return any(DATE_WORDING.search(matched.text) for matched in words)


def choose_sort_item(
    graph: Graph,
    candidate: Candidate,
    hint_words: Sequence[MatchedWords],
    question: str | None = None,
    sort_column: str | None = None,
) -> OutputItem | None:
    """Return the output column to sort the candidate by, or None if none fits.

    hint_words are the words of the ordering hint; question is the text they
    came from, used to find the column named nearest them.
    """
    if not ranks_rows(candidate):
        return None
    items = output_items(graph, candidate)
    if sort_column is not None:
        return next((item for item in items if item.name == sort_column), None)
    measures = [i for i in items if not i.is_aggregate and i.role is ColumnRole.MEASURE]
    by_measure = [item for item in measures if is_named_after_by(question, item)]
    if by_measure:
        return nearest_item(by_measure, hint_words, question, named_only=True)
    if is_date_wording(hint_words):
        dates = [i for i in items if not i.is_aggregate and i.role is ColumnRole.DATE]
        return nearest_item(dates, hint_words, question, named_only=False)
    if candidate.is_aggregation:
        return named_aggregate(graph, items, hint_words, question)
    return nearest_item(measures, hint_words, question, named_only=True)


def is_named_after_by(question: str | None, item: OutputItem) -> bool:
    """Return True if the question says "by <the item's name>"."""
    if question is None:
        return False
    return any(_says_by(question, name) for name in mention_names(item))


def _says_by(question: str, name: str) -> bool:
    """Return True if the question says "by <name>", as whole words."""
    pattern = r"(?<!\w)by\s+" + _name_regex(name) + r"(?!\w)"
    return re.search(pattern, question, re.IGNORECASE) is not None


def named_aggregate(
    graph: Graph,
    items: Sequence[OutputItem],
    hint_words: Sequence[MatchedWords],
    question: str | None,
) -> OutputItem | None:
    """Return the COUNT or AGG column the question names for the hint.

    An aggregate named right after "by" ("top 3 customer by number of
    orders") is taken. A COUNT is taken only when the question names one of
    its groups (names_its_group). Otherwise it is the one named nearest the hint, but
    None when any other table or measure of the graph is named nearer: on a
    count of customers per order, "customer with the most orders" asks for
    orders, which the candidate does not count.
    """
    aggregates = [item for item in items if item.is_aggregate]
    by_aggregate = [item for item in aggregates if is_named_after_by(question, item)]
    if by_aggregate:
        best = nearest_item(by_aggregate, hint_words, question, named_only=True)
        return best if names_its_group(question, best, items) else None
    best = nearest_item(aggregates, hint_words, question, named_only=True)
    if best is None or is_ranked_by_another(graph, question, best):
        return None
    if not names_its_group(question, best, items):
        return None
    span = words_span(hint_words)
    distance = nearest_mention(question, mention_names(best), span)
    elsewhere = nearest_mention(question, other_names(graph, best), span)
    return None if elsewhere < distance else best


def names_its_group(
    question: str | None, item: OutputItem | None, items: Sequence[OutputItem]
) -> bool:
    """Return True unless item is a grouped COUNT whose group the question
    does not name, itself or by its table (where_guards.names_a_group,
    ANT-127): "top 3 customers by number of orders" never ranks orders
    counted per ordered_at, while "the customer with the most orders" ranks
    them per customer name."""
    if question is None or item is None or not is_count_aggregate(item):
        return True
    return names_a_group(question, item, items, by_table=True)


def is_ranked_by_another(graph: Graph, question: str | None, item: OutputItem) -> bool:
    """Return True if the question ranks by another count or measure.

    That is "by number of <table>" or "by <measure>" for a table or measure
    that item does not stand for.
    """
    if question is None:
        return False
    own = set(mention_names(item))
    counts = [f"number of {readable_name(node.name)}" for node in graph.nodes]
    return any(
        _says_by(question, name)
        for name in counts + _measure_names(graph)
        if name not in own
    )


def other_names(graph: Graph, item: OutputItem) -> list[str]:
    """Return the names of the graph's tables and measures, but not item's."""
    own = set(mention_names(item))
    tables = [readable_name(node.name) for node in graph.nodes]
    return [name for name in tables + _measure_names(graph) if name not in own]


def _measure_names(graph: Graph) -> list[str]:
    """Return the readable names of the graph's measure columns."""
    return [
        readable_name(attribute.readable_name)
        for node in graph.nodes
        for attribute in node.attributes
        if attribute.role is ColumnRole.MEASURE
    ]


def nearest_item(
    items: Sequence[OutputItem],
    hint_words: Sequence[MatchedWords],
    question: str | None,
    named_only: bool,
) -> OutputItem | None:
    """Return the item the question names nearest the hint words.

    Ties and unnamed items go by output order. With named_only, an item the
    question does not name is never returned.
    """
    span = words_span(hint_words)
    ranked = [
        (nearest_mention(question, mention_names(item), span), index, item)
        for index, item in enumerate(items)
    ]
    if named_only:
        ranked = [entry for entry in ranked if entry[0] < FAR]
    if not ranked:
        return None
    return min(ranked, key=lambda entry: (entry[0], entry[1]))[2]


def words_span(hint_words: Sequence[MatchedWords]) -> MatchedWords:
    """Return one span from the first to the last of the hint words."""
    if not hint_words:
        return MatchedWords("", 0, 0)
    start = min(matched.start for matched in hint_words)
    end = max(matched.end for matched in hint_words)
    return MatchedWords(hint_words[0].text, start, end)


def _name_regex(name: str) -> str:
    """Return a regex for a column name, its words joined by spaces or "_"."""
    return r"[\s_]+".join(re.escape(part) for part in name.split())
