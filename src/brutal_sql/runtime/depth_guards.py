"""When a deeper per-group candidate may be used, and which ones (ANT-128).

pipeline_depth brings in candidates from below the top-k for a per-group
hint. A deeper candidate was picked for its operator, not for its
sentence, so the rule is the simplest strict one:

* is_plain_question: the question has no extracted value (no number other
  than the operator's own N, no date, money or label), and every word is
  a word of a hint, of a graph table or column name, or one of a few
  function words ("the", "of", "per", ...). A name, a place or any other
  word the pipeline cannot apply ("Alice", "UK", "contain") means no
  deeper candidate is used.
* fits_single_table: the candidate reads one table only (a FROM line and
  nothing after it: no JOIN, no WHERE / EXISTS, no grouping). The noun the
  question ranks (the last table word before the partition phrase,
  "orders" in "latest 2 orders per customer") names that table; every
  other table word is the partition's table; every column word is a column
  of that table.
* window_fits: in the operator's SQL, the window call's argument and its
  ORDER BY column come from that table, and its PARTITION BY column is a
  NOT NULL foreign key from that table to the partition's table (a NULL
  key would make a group of rows that have no group).
* asks_only_window_columns: every column the question names by the last
  word of its name ("amount", "id", "quantity") is one the window reads:
  its argument, ORDER BY or PARTITION BY column. "latest 2 orders amount
  per customer" asks for total_amount, which a window over ordered_at
  neither reads nor shows: refused.

What this guarantees for a deeper version: it ranks the rows of the one
table the question ranks, each row once, by a column of that table, in
groups that are rows of the partition's table. The question holds no
extracted value, no word outside the hint, graph-name and function
words, no other table than those two, and no column named by its last
word other than the window's own columns. A modifier word of a column
name on its own ("total" in "latest 2 total orders") is not read as
asking for that column. Re-scoring still chooses among the top-k and the
deeper versions.

Limit: the window call is read from the operator's SQL text with a
regular expression that allows no nested call in its argument; an
operator writing one never goes deeper.
"""

import re

from brutal_sql.candidates import Candidate
from brutal_sql.graph import EdgeType, Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.ratio_joins import FROM_LINE, own_name, unquote
from brutal_sql.runtime.value_model import Value
from brutal_sql.runtime.value_negations import is_table_word, table_words
from brutal_sql.sentences.roles import readable_name

FUNCTION_WORDS = frozenset(
    {"the", "a", "an", "of", "for", "per", "each", "every", "by", "show", "list"}
)
"""Words a plain per-group question may hold besides hint and graph words."""
WORD = re.compile(r"[a-z0-9]+")
WINDOW_CALL = re.compile(r"\w+\(([^()]*)\) OVER \(([^()]*)\)")
QUOTED_COLUMN = re.compile(r'"((?:[^"]|"")+)"\."((?:[^"]|"")+)"')
PARTITION = re.compile(r'PARTITION BY "((?:[^"]|"")+)"\."((?:[^"]|"")+)"')


def is_plain_question(
    question: str, hints: tuple[Hint, ...], values: tuple[Value, ...], graph: Graph
) -> bool:
    """Return True if the question has no value and only known words."""
    if values:
        return False
    known = _hint_words(hints) | column_words(graph) | FUNCTION_WORDS
    tables = table_words(graph)
    return all(
        word in known or is_table_word(word, tables) for word in words_of(question)
    )


def single_table(sql: str) -> str | None:
    """Return the table a candidate reads when its SQL is one SELECT line
    and one FROM line of a table under its own name; None otherwise."""
    lines = sql.split("\n")
    found = FROM_LINE.fullmatch(lines[1]) if len(lines) == 2 else None
    if found is None or not own_name(found.group(2), found.group(3)):
        return None
    return unquote(found.group(2))


def fits_single_table(
    question: str, hint: Hint, candidate: Candidate, graph: Graph
) -> bool:
    """Return True if the candidate reads one table, the question ranks
    that table, and every other table and column word fits it."""
    table = single_table(candidate.sql_template)
    partition = str(hint.parameters.get("partition", ""))
    if table is None or ranked_noun(question, hint, graph) != table:
        return False
    own_parts = _name_parts(table)
    tables, own_columns = table_words(graph), column_words(graph, table)
    for word in words_of(question):
        if is_table_word(word, tables):
            if not is_table_word(word, own_parts | {singular(partition)}):
                return False
        elif word in column_words(graph) and word not in own_columns:
            return False
    return True


def ranked_noun(question: str, hint: Hint, graph: Graph) -> str | None:
    """Return the table the question ranks: the last table named before the
    hint's partition phrase, by all the words of its name ("orders" in
    "latest 2 orders per customer", "order_items" in "top 1 order item by
    quantity per customer"); None if there is none."""
    partition = str(hint.parameters.get("partition", "")).lower()
    spans = [
        matched
        for matched in hint.words
        if partition and partition in matched.text.lower()
    ]
    if not spans:
        return None
    before = [singular(word) for word in words_of(question[: spans[0].start])]
    names = {table: _name_words(table) for table in _tables(graph)}
    for end in range(len(before), 0, -1):
        named = [
            table
            for table, words in names.items()
            if before[:end][-len(words) :] == words
        ]
        if named:
            return max(named, key=lambda table: len(names[table]))
    return None


def window_fits(sql: str, table: str, partition: str, graph: Graph) -> bool:
    """Return True if sql's first window call reads only table's columns
    and partitions by a NOT NULL foreign key from table to partition."""
    call = WINDOW_CALL.search(sql)
    if call is None:
        return False
    used = QUOTED_COLUMN.findall(" ".join(call.groups()))
    keyed = PARTITION.search(call.group(2))
    if not used or any(unquote_name(name) != table for name, _ in used):
        return False
    return keyed is not None and _is_required_key(
        graph, table, unquote_name(keyed.group(2)), partition
    )


def asks_only_window_columns(question: str, sql: str, table: str, graph: Graph) -> bool:
    """Return True if every column the question names by its head word (the
    last word of its name: "amount" for total_amount, "id" for customer_id)
    is a column the window call of sql reads: its argument, ORDER BY or
    PARTITION BY column. "latest 2 orders amount per customer" names
    total_amount, which a window over ordered_at never reads: False."""
    call = WINDOW_CALL.search(sql)
    if call is None:
        return False
    read = {
        word
        for _, column in QUOTED_COLUMN.findall(" ".join(call.groups()))
        for word in _column_name_words(graph, table, unquote_name(column))
    }
    heads = _head_words(graph, table)
    return all(word in read for word in words_of(question) if word in heads)


def words_of(question: str) -> list[str]:
    """Return the lower-case words of the question, "'s" left out."""
    return WORD.findall(question.lower().replace("'s", ""))


def column_words(graph: Graph, table: str | None = None) -> frozenset[str]:
    """Return the words of the column names of table (every table when
    None), as written and singular."""
    words = {
        word
        for node in graph.nodes
        if table is None or node.name == table
        for attribute in node.attributes
        for name in (attribute.name, attribute.readable_name)
        for word in WORD.findall(readable_name(name).lower())
    }
    return frozenset(words | {singular(word) for word in words})


def unquote_name(name: str) -> str:
    """Return a name read between double quotes, with "" made "."""
    return name.replace('""', '"')


def _column_name_words(graph: Graph, table: str, column: str) -> set[str]:
    """Return the words of a column's name and readable name, as written
    and singular."""
    names = [
        name
        for node in graph.nodes
        if node.name == table
        for attribute in node.attributes
        if attribute.name == column
        for name in (attribute.name, attribute.readable_name)
    ]
    words = {
        word for name in names for word in WORD.findall(readable_name(name).lower())
    }
    return words | {singular(word) for word in words}


def _head_words(graph: Graph, table: str) -> set[str]:
    """Return the last word of each column name of table, as written and
    singular: the word that names the column ("amount", "id", "at")."""
    heads = {
        WORD.findall(readable_name(name).lower())[-1]
        for node in graph.nodes
        if node.name == table
        for attribute in node.attributes
        for name in (attribute.name, attribute.readable_name)
        if WORD.findall(readable_name(name).lower())
    }
    return heads | {singular(word) for word in heads}


def _is_required_key(graph: Graph, table: str, column: str, target: str) -> bool:
    """Return True if table.column is a one-column NOT NULL foreign key to
    the table whose singular name words hold target."""
    node = next((node for node in graph.nodes if node.name == table), None)
    return node is not None and any(
        edge.edge_type is EdgeType.FORWARD
        and not edge.nullable
        and not edge.extra_column_pairs
        and edge.source_field == column
        and singular(target.lower()) in _name_parts(edge.target_table)
        for edge in node.edges
    )


def _tables(graph: Graph) -> list[str]:
    """Return the names of the graph's real tables (no mirror or derived)."""
    return [
        node.name
        for node in graph.nodes
        if node.mirror_of is None and node.derived_from is None
    ]


def _name_words(table: str) -> list[str]:
    """Return the singular words of a table's name, in order."""
    return [singular(part) for part in readable_name(table).split()]


def _name_parts(table: str) -> frozenset[str]:
    """Return the singular words of a table's name: order_items gives
    "order" and "item"."""
    return frozenset(singular(part) for part in readable_name(table).split())


def _hint_words(hints: tuple[Hint, ...]) -> frozenset[str]:
    """Return the lower-case words of every hint's matched text."""
    return frozenset(
        word
        for hint in hints
        for matched in hint.words
        for word in WORD.findall(matched.text.lower())
    )
