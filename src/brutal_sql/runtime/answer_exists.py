"""Does a version's [NOT] EXISTS fit the question's negation? (ANT-127)

A negation followed by a table word is an anti-join phrase: "orders with
no complaints", "orders without a complaint", "products never ordered",
"customers who never placed orders". A version answers such a question only
with a NOT EXISTS; a plain join of complaints and orders lists the very
complaint rows the question excludes. exists_fit reads both sides:

* CONTRADICTS: the question has more anti-join phrases (negated tables)
  than the version has NOT EXISTS filters ("customers with no orders and
  no complaints" needs two); or the version has a positive EXISTS on a table the
  question negates ("products without order items" answered with "who
  appears in order items"); or it has a NOT EXISTS on a table the question
  names with no negation anywhere ("orders that have order items"); or
  it selects from or joins a table the question negates.
* NAMED: the version has an EXISTS, and each one is named by the question
  with the same polarity: a NOT EXISTS on a negated table, a positive
  EXISTS on a table named in full and not negated ("orders with order
  items"). Only then may a negated comparison meet it (covers_question).
* FITS: anything else.

A negation that belongs to a comparison ("no more than 7", "not over 7",
"not after January 2026") or that reaches no table word within
PHRASE_WORDS words is no anti-join phrase. Which table the NOT EXISTS uses
is not checked: "orders with no products" is answered right by NOT EXISTS
on order_items. order_by_exists moves contradicting versions after the
others, so the best version that fits is chosen.
"""

import re
from collections.abc import Sequence
from typing import NamedTuple

from brutal_sql.graph import Graph
from brutal_sql.runtime.answer import AnswerError, ScoredVersion
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.runtime.value_negations import table_word_of, table_words
from brutal_sql.sentences.roles import readable_name

FITS = "fits"
NAMED = "named"
CONTRADICTS = "contradicts"
EXISTS_FILTER = re.compile(
    r'(NOT\s+)?EXISTS\s*\(\s*SELECT\s+1\s+FROM\s+(?:"[^"]+"\.)?"([^"]+)"',
    re.IGNORECASE,
)
"""A semi- or anti-join filter of a candidate's SQL, with its table."""
JOINED_TABLE = re.compile(r'\bJOIN\s+(?:"[^"]+"\.)?"([^"]+)"', re.IGNORECASE)
MAIN_FROM = re.compile(r'\bFROM\s+(?:"[^"]+"\.)?"([^"]+)"', re.IGNORECASE)
NEGATION = re.compile(
    r"(?<!\w)(?:not|never|no|without|zero|lacking|\w+n['’]t)(?!\w)", re.IGNORECASE
)
"""A word that may start an anti-join phrase."""
NEGATIVE_WORDS = re.compile(
    r"(?<!\w)(?:not|never|no|without|zero|lacking|empty|nothing|none|nobody"
    r"|missing|\w+n['’]t)(?!\w)",
    re.IGNORECASE,
)
"""Any word that may ask for a NOT EXISTS ("empty orders")."""
TOKEN = re.compile(r"[$€£]?\w+(?:[.,']\w+)*")
NUMBER = re.compile(r"[$€£]?\d[\d.,]*")
STOP_WORDS = frozenset(
    "more less fewer greater than over under above below much least most at"
    " in after before since until between during from equal".split()
)
"""Words that make a negation part of a comparison or a date, not a table's."""
PHRASE_WORDS = 3
"""How many words after a negation may hold the negated table word."""


class ExistsFilter(NamedTuple):
    """One [NOT] EXISTS of a candidate's SQL: its polarity, its table and
    the tables its subquery joins to that table."""

    negated: bool
    table: str
    joined: tuple[str, ...]


def exists_filters(sql: str) -> list[ExistsFilter]:
    """Return each [NOT] EXISTS filter of sql, in order."""
    found = []
    for match in EXISTS_FILTER.finditer(sql):
        rest = sql[match.end() :]
        head = rest[: _subquery_where(rest)]
        joined = tuple(JOINED_TABLE.findall(head))
        found.append(ExistsFilter(match.group(1) is not None, match.group(2), joined))
    return found


def _subquery_where(rest: str) -> int:
    """Return where the subquery's WHERE starts in rest (its end if none)."""
    where = re.search(r"\bWHERE\b", rest, re.IGNORECASE)
    return len(rest) if where is None else where.start()


def main_table(sql: str) -> str | None:
    """Return the table of the candidate's own (first) FROM, or None."""
    match = MAIN_FROM.search(sql)
    return None if match is None else match.group(1)


def main_tables(sql: str) -> set[str]:
    """Return the tables of the candidate's own FROM and JOINs (before its
    WHERE): a negated table there is joined, never excluded ("customers
    with no orders" is no join of customer and orders)."""
    head = sql[: _subquery_where(sql)]
    first = main_table(head)
    return set(JOINED_TABLE.findall(head)) | ({first} if first else set())


def negated_tables(question: str, graph: Graph | None) -> set[str]:
    """Return the tables the question negates. Each negation negates the
    table of the first table word (value_negations.table_word_of) within
    PHRASE_WORDS words after it, unless a number or a STOP_WORDS word comes
    first: "no order items" negates order_items, "never ordered" orders."""
    names = _real_tables(graph)
    words = table_words(graph)
    found: set[str] = set()
    for negation in NEGATION.finditer(question):
        rest = question[negation.end() :]
        table = _negated_table(rest, words, names)
        if table is not None:
            found.add(table)
    return found


def _negated_table(rest: str, words: frozenset[str], names: list[str]) -> str | None:
    """Return the table a negation followed by rest negates, or None."""
    for token in list(TOKEN.finditer(rest))[:PHRASE_WORDS]:
        text = token.group(0)
        if NUMBER.fullmatch(text) or text.lower() in STOP_WORDS:
            return None
        word = table_word_of(text, words)
        if word is not None:
            return _table_at(rest[token.start() :], word, names)
    return None


def _table_at(text: str, word: str, names: list[str]) -> str | None:
    """Return the table named at the start of text, longest name first;
    else the table whose name is word, else one whose name holds it."""
    for name in sorted(names, key=lambda table: -len(readable_name(table))):
        if " " in readable_name(name) and _name_pattern(name, "^").search(text):
            return name
    exact = [name for name in names if _table_words(name) == {word}]
    holding = [name for name in names if word in _table_words(name)]
    return next(iter(exact or holding), None)


def _real_tables(graph: Graph | None) -> list[str]:
    """Return the graph's table names, derived and mirror nodes left out."""
    if graph is None:
        return []
    return sorted(
        node.name
        for node in graph.nodes
        if node.derived_from is None and node.mirror_of is None
    )


def exists_fit(version: Version, question: str, graph: Graph | None) -> str:
    """Return CONTRADICTS, NAMED or FITS for the version's [NOT] EXISTS
    filters against the question's negations (see the module docstring).

    Raises AnswerError if version is not a Version or question not a string.
    """
    if not isinstance(version, Version) or not isinstance(question, str):
        raise AnswerError("exists_fit needs a Version and the question")
    sql = version.candidate.sql_template
    filters = exists_filters(sql)
    negated = negated_tables(question, graph)
    if _contradicts(filters, negated, question) or main_tables(sql) & negated:
        return CONTRADICTS
    words = _words_of(negated)
    named = bool(filters) and all(
        (
            bool(_table_words(item.table) & words)
            if item.negated
            else _is_named(item.table, question)
        )
        for item in filters
    )
    return NAMED if named else FITS


def _contradicts(filters: list[ExistsFilter], negated: set[str], question: str) -> bool:
    """Return True if the filters contradict the negated tables."""
    if len(negated) > sum(item.negated for item in filters):
        return True
    for item in filters:
        if not item.negated and item.table in negated:
            return True
        if item.negated and _unasked_not_exists(item, negated, question):
            return True
    return False


def _unasked_not_exists(item: ExistsFilter, negated: set[str], question: str) -> bool:
    """Return True if the question does not ask for this NOT EXISTS: it
    names its table with no negation anywhere, or its subquery joins a
    table the question neither names nor negates ("customers without
    orders" is no NOT EXISTS of orders joined to order items)."""
    if _is_named(item.table, question) and not NEGATIVE_WORDS.search(question):
        return True
    return any(
        not _is_named(table, question) and table not in negated for table in item.joined
    )


def _words_of(tables: set[str]) -> set[str]:
    """Return the singular words of the tables' names."""
    return {word for table in tables for word in _table_words(table)}


def _table_words(table: str) -> set[str]:
    """Return the singular words of a table's name: order_items gives
    "order" and "item"."""
    return {singular(part) for part in readable_name(table).split()}


def _is_named(table: str, question: str) -> bool:
    """Return True if the question names the table in full: "order items",
    "complaint" or "complaints"."""
    return _name_pattern(table).search(question) is not None


def _name_pattern(table: str, anchor: str = r"(?<!\w)") -> re.Pattern[str]:
    """Return a pattern for the table's readable name, its last word
    singular or plural, after anchor."""
    parts = readable_name(table).split() or [table]
    last = re.escape(singular(parts[-1])) + "s?"
    body = r"\s+".join([*(re.escape(part) for part in parts[:-1]), last])
    return re.compile(anchor + body + r"(?!\w)", re.IGNORECASE)


def order_by_exists(
    scored: Sequence[ScoredVersion], question: str, graph: Graph | None
) -> list[ScoredVersion]:
    """Return scored with every version whose [NOT] EXISTS contradicts the
    question moved last; both parts keep their order. Raises AnswerError
    if scored is not a sequence of ScoredVersions."""
    if not isinstance(scored, Sequence) or not all(
        isinstance(item, ScoredVersion) for item in scored
    ):
        raise AnswerError("scored must be a sequence of ScoredVersion")
    fit = [exists_fit(item.version, question, graph) != CONTRADICTS for item in scored]
    first = [item for item, keep in zip(scored, fit) if keep]
    return first + [item for item, keep in zip(scored, fit) if not keep]
