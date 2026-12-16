"""Choose the output column an ordering sorts by (M5.07).

The column comes, in this order, from:

1. the hint's own sort_column, e.g. "agg1" from AGG fill's "the most"
   (ANT-97). It must be one of the candidate's output columns;
2. date wording ("latest", "earliest", "most recent", "last", "first"):
   a date column of the output, the one named nearest the hint first;
3. an aggregation candidate: its COUNT or AGG column named nearest the
   hint, else its first one ("customer with the most orders" sorts by
   count_orders);
4. a plain candidate: the measure column the question names nearest the
   hint ("top 3 orders by total amount"). An unnamed measure is not a
   guess, so it gives no column.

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
    if is_date_wording(hint_words):
        dates = [i for i in items if not i.is_aggregate and i.role is ColumnRole.DATE]
        return nearest_item(dates, hint_words, question, named_only=False)
    if candidate.is_aggregation:
        aggregates = [item for item in items if item.is_aggregate]
        return nearest_item(aggregates, hint_words, question, named_only=False)
    measures = [
        item
        for item in items
        if not item.is_aggregate and item.role is ColumnRole.MEASURE
    ]
    return nearest_item(measures, hint_words, question, named_only=True)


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
