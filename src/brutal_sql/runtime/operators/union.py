"""The UNION operator: root rows that meet one condition or another (M5.13).

Pattern 14, "Customers who placed an order or made a complaint", takes two
retrieved candidates rooted at the same table:

    SELECT "customer"."id"
    FROM "joins_shop"."customer" AS "customer"
    WHERE EXISTS (SELECT 1 FROM "joins_shop"."orders" AS "orders" WHERE ...)
    UNION
    SELECT "customer"."id"
    FROM "joins_shop"."customer" AS "customer"
    WHERE EXISTS (SELECT 1 FROM "joins_shop"."complaints" AS "complaints" ...)

and says "customer who placed orders or customer who filed complaints."
(INTERSECT and EXCEPT are SEMI and ANTI joins already.)

The parameters are "other", the second Candidate, "hint", the "or" Hint
from read_hints, and "question", the text it came from. The operator
applies only when:

* both candidates have a UnionShape (union_shape.py): their rows are rows of
  the same root, with the same output columns and the root's key, kept by
  [NOT] EXISTS conditions, and their SQL differs;
* the hint has one "or"; the part before it names the root and exactly the
  first candidate's EXISTS tables, the part after it exactly the second's;
* the first part has no negation ("customers who never placed an order or
  made a complaint" means neither), and the second part is negated exactly
  when the second candidate is a NOT EXISTS.

UNION keeps distinct rows, and each row holds the root's key, so every root
row is listed once. The result is no longer a plain SELECT, so WHERE, ORDER
BY and the other operators refuse it. No value is bound, and no question
text reaches the SQL or the sentence. applies_to never raises on what the
question gave; a candidate that is not a Candidate, parameters that are not
a mapping, an "other" that is not a Candidate or a "hint" that is not a
union Hint raise OperatorError.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import (
    FULL_STOP,
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
)
from brutal_sql.runtime.operators.union_shape import UnionShape, union_shape
from brutal_sql.runtime.operators.union_words import (
    branch_negation,
    is_negated,
    named_tables,
    question_parts,
)

UNION = "union"
MAX_PAIRS = 3
"""The most candidate pairs tried for one question, best-ranked first."""
VARIANT_LENGTH = 12


@dataclass(frozen=True)
class UnionRequest:
    """The second candidate and the question's text before and after "or"."""

    other: Candidate
    first_part: str
    second_part: str


@dataclass(frozen=True)
class UnionPair:
    """The two candidates a UNION joins, in the question's order."""

    first: UnionShape
    second: UnionShape


class UnionOperator(Operator):
    """Join two candidates rooted at the same table with UNION."""

    name = UNION

    def __init__(self, graph: Graph) -> None:
        """Keep the graph the root keys and table names come from.

        Raises OperatorError if graph is not a Graph.
        """
        if not isinstance(graph, Graph):
            raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
        self._graph = graph

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if the candidate and "other" make the question's UNION.

        Returns False with no "other" or "hint". Raises OperatorError as the
        module docstring says.
        """
        return self.choose(candidate, parameters) is not None

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the UNION of both SELECTs and the joined sentence.

        Raises OperatorError if the operator does not apply.
        """
        pair = self.choose(candidate, parameters)
        if pair is None:
            raise OperatorError(
                f"operator {UNION!r} does not apply to {candidate.candidate_id!r}"
            )
        first, second = pair.first.candidate, pair.second.candidate
        return Rewrite(
            sql_template=f"{first.sql_template}\nUNION\n{second.sql_template}",
            slots=(),
            value_slots=(),
            phrase="",
            sentence=union_sentence(first, second),
            variant=union_variant(second),
        )

    def choose(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> UnionPair | None:
        """Return the two shapes to join, or None if the operator does not apply."""
        require_operator_input(candidate, parameters)
        request = read_union_request(parameters)
        if request is None:
            return None
        first = union_shape(self._graph, candidate)
        second = union_shape(self._graph, request.other)
        if first is None or second is None or not can_pair(first, second):
            return None
        if not self._parts_match(request, first, second):
            return None
        return UnionPair(first, second)

    def _parts_match(
        self, request: UnionRequest, first: UnionShape, second: UnionShape
    ) -> bool:
        """Return True if each part of the question names one candidate's tables."""
        first_named = named_tables(self._graph, request.first_part)
        second_named = named_tables(self._graph, request.second_part)
        root = {first.root}
        return (
            first.root in first_named
            and not is_negated(request.first_part)
            and not first.negated
            and first.tables == first_named - root
            and second.tables == second_named - root
            and second.negated == branch_negation(request.second_part)
        )


def can_pair(first: UnionShape, second: UnionShape) -> bool:
    """Return True for two different candidates of one root and one output."""
    one, two = first.candidate, second.candidate
    return (
        first.root == second.root
        and one.output_columns == two.output_columns
        and one.sql_template != two.sql_template
    )


def read_union_request(parameters: OperatorParameters) -> UnionRequest | None:
    """Return the second candidate and the question's two parts, or None.

    Raises OperatorError only if "other" or "hint" is there but has the
    wrong type: that is a caller's mistake, not the question's.
    """
    other, hint = parameters.get("other"), parameters.get("hint")
    question = parameters.get("question")
    if other is None or hint is None:
        return None
    if not isinstance(other, Candidate):
        raise OperatorError(f"'other' must be a Candidate, got {type(other).__name__}")
    if not isinstance(hint, Hint) or hint.operator != UNION:
        raise OperatorError(f"'hint' must be a {UNION!r} Hint")
    parts = question_parts(hint, question) if isinstance(question, str) else None
    return None if parts is None else UnionRequest(other, *parts)


def union_pairs(
    operator: UnionOperator,
    candidates: Sequence[Candidate],
    hint: Hint | None,
    question: str,
) -> tuple[tuple[Candidate, Candidate], ...]:
    """Return the (first, second) pairs the UNION applies to, of the first tried.

    candidates are the retrieved top-k, best first. Only the first
    MAX_PAIRS pairs by rank are tried, (0, 1), (0, 2), (1, 2), each in the
    order that fits the question; a pair that does not fit is dropped, not
    replaced. No hint gives no pairs.
    """
    if hint is None:
        return ()
    found = (
        _fitting_order(operator, candidates[earlier], candidates[later], hint, question)
        for earlier, later in ranked_pairs(len(candidates))[:MAX_PAIRS]
    )
    return tuple(pair for pair in found if pair is not None)


def ranked_pairs(count: int) -> list[tuple[int, int]]:
    """Return the index pairs of count candidates by rank: (0, 1), (0, 2), (1, 2)..."""
    return [(earlier, later) for later in range(count) for earlier in range(later)]


def _fitting_order(
    operator: UnionOperator, one: Candidate, two: Candidate, hint: Hint, question: str
) -> tuple[Candidate, Candidate] | None:
    """Return (one, two) or (two, one), whichever the UNION applies to."""
    for first, second in ((one, two), (two, one)):
        parameters = {"other": second, "hint": hint, "question": question}
        if operator.applies_to(first, parameters):
            return first, second
    return None


def union_sentence(first: Candidate, second: Candidate) -> str:
    """Return "<sentence A> or <sentence B>", with one full stop at the end."""
    stem = first.sentence.rstrip().removesuffix(FULL_STOP).rstrip()
    end = second.sentence.strip().removesuffix(FULL_STOP).rstrip()
    return f"{stem} or {end}{FULL_STOP}"


def union_variant(second: Candidate) -> str:
    """Return a short tag of the second candidate's id, so each pair's id differs."""
    digest = hashlib.sha256(second.candidate_id.encode("utf-8")).hexdigest()
    return digest[:VARIANT_LENGTH]
