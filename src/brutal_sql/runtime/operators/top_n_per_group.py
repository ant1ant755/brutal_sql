"""The top-N-per-group operator: keep the first N rows of each group (M5.08).

    "latest 2 orders per customer" on
        SELECT "orders"."id", "orders"."customer_id", "orders"."ordered_at"
        FROM "joins_shop"."orders" AS "orders"
    -> SELECT * FROM (
       SELECT ..., ROW_NUMBER() OVER (PARTITION BY "orders"."customer_id"
           ORDER BY "orders"."ordered_at" DESC NULLS LAST) AS "rn"
       FROM "joins_shop"."orders" AS "orders"
       ) AS "ranked"
       WHERE "ranked"."rn" {op1} {value1}
       phrase "latest 2 per customer", bound {"value1": 2}

The parameters are "hint", a top_n_per_group Hint of read_hints, and
optionally "question", the text it came from. The hint gives:

* direction: "ASC" or "DESC", nothing else;
* n: how many rows to keep per group, a whole number from 1 to BIGINT_MAX
  (1 when missing). It is bound as a query parameter, never written into
  the SQL (ranking_sql.py);
* partition: the "each / per" word, resolved to an output column by
  partition_columns.choose_partition. A partition whose groups hold one row
  each ranks nothing, so the operator does not apply there
  (group_sizes.is_one_row_per_group).

The sort column is chosen as for ORDER BY / LIMIT (order_columns.py). The
question's "ties" or "including ties" picks RANK instead of ROW_NUMBER, so
rows tied on the N-th place are all kept. ROW_NUMBER breaks ties by the
selected primary keys, ASC (rank_rules.tie_break_keys), so tied rows always
get the same places. The operator does not apply when the partition can be
NULL or the sort column is shared by a whole group (rank_rules, ANT-130).

applies_to never raises on what the question gave: a bad direction, n or
partition, or a question that is not a string, only means the operator does
not apply. A candidate that is not a Candidate, parameters that are not a
mapping, or a "hint" that is not a top_n_per_group Hint raise OperatorError.
"""

from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, Graph, ValueSlot
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
)
from brutal_sql.runtime.operators.group_sizes import is_one_row_per_group
from brutal_sql.runtime.operators.order_columns import choose_sort_item
from brutal_sql.runtime.operators.partition_columns import (
    PartitionColumn,
    choose_partition,
)
from brutal_sql.runtime.operators.rank_rules import (
    partition_may_be_null,
    sorts_by_group_column,
    tie_break_keys,
)
from brutal_sql.runtime.operators.ranking_sql import (
    RANK,
    RANK_COLUMN,
    rank_function,
    rank_slot,
    rank_within_groups,
)
from brutal_sql.runtime.operators.select_items import OutputItem, output_items
from brutal_sql.runtime.operators.sql_clauses import (
    BIGINT_MAX,
    DIRECTIONS,
    has_ordering,
    is_plain_select,
)
from brutal_sql.runtime.operators.where_binding import has_open_slot
from brutal_sql.runtime.operators.where_filter import next_slot_number

TOP_N_PER_GROUP = "top_n_per_group"
DEFAULT_ROW_COUNT = 1


@dataclass(frozen=True)
class GroupRequest:
    """What a top_n_per_group hint asks for, checked."""

    hint: Hint
    direction: str
    n: int
    partition: str
    question: str | None


@dataclass(frozen=True)
class TopNPerGroup:
    """The ranking chosen for one candidate."""

    partition: PartitionColumn
    item: OutputItem
    direction: str
    n: int
    function: str
    tie_breaks: tuple[str, ...] = ()


class TopNPerGroupOperator(Operator):
    """Rank a candidate's rows within each group and keep the first N."""

    name = TOP_N_PER_GROUP

    def __init__(self, graph: Graph) -> None:
        """Keep the graph the column roles come from.

        Raises OperatorError if graph is not a Graph.
        """
        if not isinstance(graph, Graph):
            raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
        self._graph = graph

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if the hint finds a partition and a sort column.

        Returns False with no "hint", or when the hint or question is not
        usable. Raises OperatorError as the module docstring says.
        """
        return self.choose(candidate, parameters) is not None

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the ranked SQL, its new value slot, phrase and bound n.

        Raises OperatorError if the operator does not apply.
        """
        ranking = self.choose(candidate, parameters)
        if ranking is None:
            raise OperatorError(
                f"operator {TOP_N_PER_GROUP!r} does not apply to "
                f"{candidate.candidate_id!r}"
            )
        slot = rank_slot(next_slot_number(candidate))
        return Rewrite(
            sql_template=ranked_sql(candidate, ranking, slot),
            slots=candidate.slots + (slot.slot_id,),
            value_slots=candidate.value_slots + (slot,),
            phrase=group_phrase(ranking),
            output_columns=candidate.output_columns + (RANK_COLUMN,),
            bound_values=((slot.slot_id, ranking.n),),
        )

    def choose(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> TopNPerGroup | None:
        """Return the ranking for the candidate, or None if it does not apply."""
        require_operator_input(candidate, parameters)
        request = read_group_request(parameters)
        if request is None or not can_rank(candidate):
            return None
        partition = choose_partition(self._graph, candidate, request.partition)
        item = choose_sort_item(
            self._graph, candidate, request.hint.words, request.question
        )
        if partition is None or item is None or item.name == partition.item.name:
            return None
        if not groups_are_sound(self._graph, candidate, partition.item, item):
            return None
        function = rank_function(request.question)
        keys = ()
        if function != RANK:
            items = output_items(self._graph, candidate)
            keys = tie_break_keys(self._graph, items, (partition.item, item))
        return TopNPerGroup(
            partition, item, request.direction, request.n, function, keys
        )


def ranked_sql(candidate: Candidate, ranking: TopNPerGroup, slot: ValueSlot) -> str:
    """Return the candidate's SQL ranked within its groups, cut at slot."""
    return rank_within_groups(
        candidate.sql_template,
        ranking.function,
        ranking.partition.item.expression,
        ranking.item.expression,
        ranking.direction,
        slot,
        tie_breaks=ranking.tie_breaks,
    )


def groups_are_sound(
    graph: Graph, candidate: Candidate, partition: OutputItem, item: OutputItem
) -> bool:
    """Return True if the groups hold more than one row, the partition is
    never NULL, and the sort column is not shared by a whole group
    (rank_rules)."""
    if is_one_row_per_group(graph, candidate, partition):
        return False
    if partition_may_be_null(graph, candidate.sql_template, partition):
        return False
    return not sorts_by_group_column(graph, partition, item)


def can_rank(candidate: Candidate) -> bool:
    """Return True if the candidate's SQL can be wrapped in a ranking.

    It must be a plain SELECT with no ordering, no open value slot (WHERE
    binds that first), and no output column already named "rn".
    """
    sql = candidate.sql_template
    if not is_plain_select(sql) or has_ordering(sql) or has_open_slot(candidate):
        return False
    return not any(
        column.rsplit(".", 1)[-1] == RANK_COLUMN for column in candidate.output_columns
    )


def read_group_request(parameters: OperatorParameters) -> GroupRequest | None:
    """Return the checked hint and question, or None if they are not usable.

    Raises OperatorError only if "hint" is there but is not a
    top_n_per_group Hint: that is a caller's mistake, not the question's.
    """
    hint, question = parameters.get("hint"), parameters.get("question")
    if hint is None:
        return None
    if not isinstance(hint, Hint) or hint.operator != TOP_N_PER_GROUP:
        raise OperatorError(f"'hint' must be a {TOP_N_PER_GROUP!r} Hint")
    if question is not None and not isinstance(question, str):
        return None
    direction = hint.parameters.get("direction")
    n = hint.parameters.get("n", DEFAULT_ROW_COUNT)
    partition = hint.parameters.get("partition")
    if type(direction) is not str or direction not in DIRECTIONS:
        return None
    if type(n) is not int or not 1 <= n <= BIGINT_MAX:
        return None
    if not isinstance(partition, str) or not partition.strip():
        return None
    return GroupRequest(hint, direction, n, partition, question)


def group_phrase(ranking: TopNPerGroup) -> str:
    """Return the words the ranking adds to the sentence.

    "latest 3 per customer", "earliest 3 per customer", "top 3 by total
    amount per category", "bottom 3 by ...", with " including ties" for RANK.
    """
    item, descending = ranking.item, ranking.direction == "DESC"
    group = f"per {ranking.partition.words}"
    if item.role is ColumnRole.DATE and not item.is_aggregate:
        start = f"{'latest' if descending else 'earliest'} {ranking.n}"
    else:
        start = f"{'top' if descending else 'bottom'} {ranking.n} by {item.words}"
    ties = " including ties" if ranking.function == RANK else ""
    return f"{start} {group}{ties}"
