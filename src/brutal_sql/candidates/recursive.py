"""Recursive candidates: two fixed templates for each self-referencing FK.

Pattern 16, "everyone who works under john, at every level", can't come from
join combinations: a mirror table (ANT-9) gives one level only. Each mirror
node therefore gets exactly two candidates, built from a fixed recursive
template (sql/recursive_sql.py):

    BELOW  employee reports to managers, at any level, under ___.
    ABOVE  managers above employee ___, at any level.

Each has one value slot, value1, the key of the starting row, compared with
"=" only. fill_recursive_candidate fills it with fill_value_slots (M4.09), so
the value is always a bound parameter, never SQL text.

recursive_search_candidates turns them into Candidate records with the
value slot (ANT-117), so the question can find them. They are opt-in:
build_candidates adds them only with searchable=True, so the default
pipeline's output is unchanged. max_depth must be from 1 to 100.
"""

from dataclasses import dataclass

from brutal_sql.candidates.model import Candidate, CandidateError
from brutal_sql.graph import (
    Graph,
    MirrorSource,
    RecursiveDirection,
    TableColumn,
    ValueSlot,
    ValueType,
)
from brutal_sql.sentences.recursive import mirror_edge, mirror_node, recursive_sentence
from brutal_sql.sql import FilledQuery, ValueSlotTemplate, fill_value_slots
from brutal_sql.sql.recursive_sql import (
    DEFAULT_MAX_DEPTH,
    build_recursive_sql,
    recursive_output_columns,
)

KEY_OPERATOR = "="
"""The starting row is picked by its key, so the only operator is equality."""


@dataclass(frozen=True)
class RecursiveCandidate:
    """One recursive template of a self-reference, with its sentence.

    candidate_id is "recursive/<edge_id>/<direction>". template holds the SQL
    with one {op1} {value1} slot; output_columns are "table.column" names.
    """

    candidate_id: str
    sentence: str
    template: ValueSlotTemplate
    direction: RecursiveDirection
    mirror_table: str
    edge_id: str
    output_columns: tuple[str, ...]


def recursive_candidates(
    graph: Graph,
    value_type: ValueType = ValueType.NUMBER,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> list[RecursiveCandidate]:
    """Return two candidates (BELOW, then ABOVE) for each mirror node of graph.

    value_type is the type of the self-referenced key (the graph keeps column
    roles, not SQL types). Mirrors come in graph order. Raises CandidateError
    if graph is not a Graph, value_type is not a ValueType, max_depth is not
    an int of at least 1, or a mirror's edge has no annotated verb.
    """
    if not isinstance(graph, Graph):
        raise CandidateError(f"not a Graph: {graph!r}")
    if not isinstance(value_type, ValueType):
        raise CandidateError(f"value_type must be a ValueType, got {value_type!r}")
    return [
        recursive_candidate(graph, node.name, direction, value_type, max_depth)
        for node in graph.nodes
        if node.is_mirror
        for direction in RecursiveDirection
    ]


def recursive_candidate(
    graph: Graph,
    mirror_name: str,
    direction: RecursiveDirection,
    value_type: ValueType = ValueType.NUMBER,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> RecursiveCandidate:
    """Return the candidate of one mirror node in one direction.

    Raises CandidateError for an unknown mirror, a bad direction, value_type
    or max_depth, or a mirror edge without an annotated verb.
    """
    try:
        mirror = mirror_node(graph, mirror_name)
        edge_id = mirror_edge(graph, mirror).edge_id
        sentence = recursive_sentence(graph, mirror_name, direction)
        source = mirror.mirror_of
        sql = build_recursive_sql(graph.schema_name, source, direction, max_depth)
        template = ValueSlotTemplate(sql, (key_slot(source, direction, value_type),))
    except ValueError as error:
        raise CandidateError(str(error)) from error
    columns = tuple(
        f"{source.physical_table}.{column}"
        for column in recursive_output_columns(source)
    )
    candidate_id = f"recursive/{edge_id}/{direction}"
    return RecursiveCandidate(
        candidate_id, sentence, template, direction, mirror.name, edge_id, columns
    )


def key_slot(
    source: MirrorSource, direction: RecursiveDirection, value_type: ValueType
) -> ValueSlot:
    """Return the value1 slot: the column the starting key is compared with.

    BELOW compares the referencing column (manager_id = john's key); ABOVE
    the referenced column (id = tom's key). Raises ValueSlotError for a bad
    value_type.
    """
    column = (
        source.referencing_column
        if direction is RecursiveDirection.BELOW
        else source.referenced_column
    )
    return ValueSlot(
        "value1",
        TableColumn(source.physical_table, column),
        value_type,
        (KEY_OPERATOR,),
    )


def fill_recursive_candidate(
    candidate: RecursiveCandidate, value: object
) -> FilledQuery:
    """Return the candidate's SQL with value as the bound parameter value1.

    Raises SqlBuildError (from fill_value_slots) if value does not have the
    slot's type; the message never repeats the value. Raises CandidateError
    if candidate is not a RecursiveCandidate.
    """
    if not isinstance(candidate, RecursiveCandidate):
        raise CandidateError(f"not a RecursiveCandidate: {type(candidate).__name__}")
    return fill_value_slots(candidate.template, {"op1": KEY_OPERATOR, "value1": value})


def recursive_search_candidates(
    graph: Graph, max_depth: int = DEFAULT_MAX_DEPTH
) -> list[Candidate]:
    """Return recursive_candidates(graph) as Candidate records, in order.

    Each has tree key "recursive/<edge_id>", no shape id, and the value slot
    value1 (operator "=" only). Raises CandidateError as recursive_candidates
    does, e.g. for a max_depth that is not an int from 1 to 100.
    """
    return [
        searchable_recursive_candidate(each)
        for each in recursive_candidates(graph, max_depth=max_depth)
    ]


def searchable_recursive_candidate(recursive: RecursiveCandidate) -> Candidate:
    """Return one recursive candidate as a Candidate record.

    Raises CandidateError if recursive is not a RecursiveCandidate.
    """
    if not isinstance(recursive, RecursiveCandidate):
        raise CandidateError(f"not a RecursiveCandidate: {type(recursive).__name__}")
    template = recursive.template
    return Candidate(
        recursive.candidate_id,
        recursive.sentence,
        template.sql,
        tuple(slot.slot_id for slot in template.value_slots),
        f"recursive/{recursive.edge_id}",
        "",
        recursive.output_columns,
        template.value_slots,
    )
