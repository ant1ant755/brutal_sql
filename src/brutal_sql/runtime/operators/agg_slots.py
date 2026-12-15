"""The AGG slots of a candidate: which column each aggregates (M5.06).

An AGG slot is an {aggN} function name the question picks at runtime. It sits
on the SELECT line of an aggregation candidate, or inside the subquery of a
derived summary (ANT-117), possibly around a zero-filled COUNT:

    {agg1}("orders"."total_amount") AS "agg1"
    {agg2}(COALESCE("orders_by_customer"."count_orders", 0)) AS "agg2"

agg_slot_columns reads the column inside each slot's brackets, with the words
a sentence and a question use for it ("total amount", "number of orders").

rename_aggregates rewrites the sentence's neutral "aggregate of <words>" to
match each slot's function:

    SUM  "total of total amount"     AVG  "average of total amount"
    MAX  "highest total amount"      MIN  "lowest total amount"
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph, TableColumn
from brutal_sql.runtime.operators.select_items import QUALIFIED
from brutal_sql.sentences.roles import readable_name

SLOT_OPENING = re.compile(r"\{(agg[1-9][0-9]*)\}\(")
AGGREGATE_OF = "aggregate of"
FUNCTION_PHRASES = {
    "SUM": "total of {words}",
    "AVG": "average of {words}",
    "MAX": "highest {words}",
    "MIN": "lowest {words}",
}


@dataclass(frozen=True)
class AggSlotColumn:
    """One AGG slot and the column it aggregates.

    words is how the sentence names the column ("total amount"); names are
    the words a question may use for it. output_column is the candidate's
    output column that shows the slot's result, or None if none does.
    """

    slot_id: str
    column: TableColumn
    words: str
    names: tuple[str, ...]
    output_column: str | None


def agg_slot_columns(graph: Graph, candidate: Candidate) -> tuple[AggSlotColumn, ...]:
    """Return the AGG slots of candidate in slot order, each with its column.

    A slot repeated in the template (e.g. by a HAVING) is listed once. A slot
    whose brackets hold no "table"."column" is left out.
    """
    found: dict[str, AggSlotColumn] = {}
    template = candidate.sql_template
    for opening in SLOT_OPENING.finditer(template):
        slot_id = opening.group(1)
        column = _first_column(template[opening.end() :])
        if slot_id in found or column is None:
            continue
        words = _column_words(graph, column)
        names = (words, readable_name(column.column))
        output = _output_column(candidate.output_columns, slot_id)
        found[slot_id] = AggSlotColumn(slot_id, column, words, names, output)
    return tuple(sorted(found.values(), key=lambda slot: int(slot.slot_id[3:])))


def _first_column(text: str) -> TableColumn | None:
    """Return the first "table"."column" before the slot's brackets close."""
    depth = 1
    for index, character in enumerate(text):
        depth += {"(": 1, ")": -1}.get(character, 0)
        if depth == 0:
            match = QUALIFIED.search(text[:index])
            if match is None:
                return None
            return TableColumn(*(part.replace('""', '"') for part in match.groups()))
    return None


def _column_words(graph: Graph, column: TableColumn) -> str:
    """Return the column's readable name, or its own name if not in graph."""
    for node in graph.nodes:
        for attribute in node.attributes:
            if node.name == column.table and attribute.name == column.column:
                return readable_name(attribute.readable_name)
    return readable_name(column.column)


def _output_column(output_columns: Sequence[str], slot_id: str) -> str | None:
    """Return the output column named slot_id or "<table>.<slot_id>"."""
    for name in output_columns:
        if name == slot_id or name.endswith("." + slot_id):
            return name
    return None


def rename_aggregates(
    sentence: str, slots: Sequence[AggSlotColumn], functions: Mapping[str, str]
) -> str:
    """Return sentence with each slot's "aggregate of <words>" rewritten.

    Slots with longer words go first, and every occurrence of a slot's
    phrase is rewritten, so a nested "aggregate of aggregate of total
    amount" reads right. When two slots read the same words but have
    different functions, their phrase keeps "aggregate of". A phrase the
    sentence lacks is left alone.
    """
    for slot in sorted(slots, key=lambda slot: -len(slot.words)):
        same_words = {
            functions[other.slot_id] for other in slots if other.words == slot.words
        }
        if len(same_words) != 1:
            continue
        phrase = FUNCTION_PHRASES[functions[slot.slot_id]].format(words=slot.words)
        sentence = _phrase_pattern(slot.words).sub(phrase, sentence)
    return sentence


def _phrase_pattern(words: str) -> re.Pattern[str]:
    """Return a whole-word pattern for "aggregate of <words>"."""
    return re.compile(r"(?<!\w)" + re.escape(f"{AGGREGATE_OF} {words}") + r"(?!\w)")
