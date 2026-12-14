"""Value slots in the Candidate record and in candidate files (ANT-117)."""

import dataclasses
import json

import pytest

from brutal_sql.candidates import (
    CandidateError,
    CandidateStoreError,
    Caps,
    StoredCandidates,
    candidates_from_jsonl,
    candidates_to_jsonl,
    recursive_search_candidates,
    value_slot_candidates,
)
from brutal_sql.candidates.candidate_records import (
    candidate_to_record,
    value_slots_from_records,
    value_slots_to_records,
)
from brutal_sql.candidates.test_model import PLAIN
from brutal_sql.graph import JoinType, TableColumn, ValueSlot
from brutal_sql.graph.test_mirror_join_trees import make_staff_graph
from brutal_sql.sentences.test_derived import GRAPH, one_edge_tree

CAPS = Caps(2, 1, 1, 1, 1000)
SEMI_ORDERS = one_edge_tree(GRAPH, "orders_by_customer", JoinType.SEMI)
MORE_THAN = value_slot_candidates(GRAPH, SEMI_ORDERS)[0]
RECORD = {
    "slot_id": "value1",
    "table": "orders_by_customer",
    "column": "count_orders",
    "value_type": "number",
    "operators": [">"],
}


def test_value_slot_candidates_round_trip_through_a_file() -> None:
    candidates = value_slot_candidates(GRAPH, SEMI_ORDERS)
    text = candidates_to_jsonl(candidates, GRAPH, CAPS)
    assert candidates_from_jsonl(text, GRAPH) == StoredCandidates(CAPS, candidates)


def test_recursive_candidates_round_trip_through_a_file() -> None:
    staff = make_staff_graph()
    candidates = recursive_search_candidates(staff)
    text = candidates_to_jsonl(candidates, staff, CAPS)
    assert candidates_from_jsonl(text, staff).candidates == candidates


def test_value_slots_are_written_as_plain_records() -> None:
    assert candidate_to_record(MORE_THAN)["value_slots"] == [RECORD]
    assert value_slots_to_records(MORE_THAN.value_slots) == [RECORD]
    assert value_slots_from_records([RECORD]) == MORE_THAN.value_slots


def test_a_candidate_without_value_slots_has_no_value_slots_key() -> None:
    assert "value_slots" not in candidate_to_record(PLAIN)
    line = candidates_to_jsonl([PLAIN], GRAPH, CAPS).split("\n")[1]
    assert "value_slots" not in json.loads(line)


@pytest.mark.parametrize(
    "records",
    [
        "value1",
        [{**RECORD, "extra": 1}],
        [{**RECORD, "value_type": "colour"}],
        [{**RECORD, "operators": "> "}],
        [{**RECORD, "operators": ["LIKE"]}],
        [{**RECORD, "slot_id": "op1"}],
        [{**RECORD, "table": ""}],
    ],
)
def test_bad_value_slot_records_raise(records: object) -> None:
    with pytest.raises(CandidateError, match="value.slot"):
        value_slots_from_records(records)


def test_a_bad_value_slot_line_names_the_line() -> None:
    lines = candidates_to_jsonl([MORE_THAN], GRAPH, CAPS).split("\n")
    record = json.loads(lines[1])
    record["value_slots"] = [{**RECORD, "operators": ["LIKE"]}]
    lines[1] = json.dumps(record)
    with pytest.raises(CandidateStoreError, match="line 2"):
        candidates_from_jsonl("\n".join(lines), GRAPH)


def test_value_slots_must_match_the_listed_slots() -> None:
    with pytest.raises(CandidateError, match="value slots"):
        dataclasses.replace(MORE_THAN, slots=())


def test_value_slots_must_match_the_sql_markers() -> None:
    other = ValueSlot("value2", TableColumn("orders_by_customer", "count_orders"))
    with pytest.raises(CandidateError, match="value_slots"):
        dataclasses.replace(MORE_THAN, slots=("value2",), value_slots=(other,))


def test_value_slots_must_be_a_tuple() -> None:
    with pytest.raises(CandidateError, match="value_slots must be a tuple"):
        dataclasses.replace(MORE_THAN, value_slots=list(MORE_THAN.value_slots))


def test_value_slots_must_be_value_slots() -> None:
    with pytest.raises(CandidateError, match="value_slots"):
        dataclasses.replace(MORE_THAN, value_slots=("value1",))
