"""prepare_schema with derived nodes on joins_shop (ANT-117, fake encoder).

with_derived_nodes builds the searchable candidates of the extended graph:
summaries, "more than N" filters and recursive queries, in their own
".derived" files next to the default run's. Never skipped: start the
database with `docker compose up -d`.
"""

from pathlib import Path

import pytest

from brutal_sql.candidates import Caps, load_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import answer
from brutal_sql.flow.prepared_schema import schema_files
from brutal_sql.flow.test_prepared_schema_postgres import SMALL_CAPS, prepare

pytestmark = pytest.mark.postgres

MORE_THAN = "customer with number of orders greater than ___."


def test_derived_run_finds_value_slot_and_recursive_candidates(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    prepared = prepare(joins_shop_schema, tmp_path, with_derived_nodes=True)
    sentences = {candidate.sentence for candidate in prepared.candidates}
    assert MORE_THAN in sentences
    assert any(c.tree_key.startswith("recursive/") for c in prepared.candidates)
    top = answer(prepared, MORE_THAN, 1).matches[0]
    assert top.candidate.sentence == MORE_THAN
    assert top.candidate.value_slots[0].operators == (">",)


def test_derived_and_default_runs_keep_their_own_files(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    default = prepare(joins_shop_schema, tmp_path)
    derived = prepare(joins_shop_schema, tmp_path, with_derived_nodes=True)
    files = schema_files(tmp_path, "joins_shop", SMALL_CAPS, derived=True)
    assert files.candidates_file.name.endswith(".derived.candidates.jsonl")
    assert len(derived.candidates) > len(default.candidates)
    stored = load_candidates(files.candidates_file, derived.graph)
    assert stored.candidates == derived.candidates
    again = prepare(joins_shop_schema, tmp_path)
    assert again.candidates == default.candidates


def test_default_run_has_no_value_slot_candidate(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    prepared = prepare(joins_shop_schema, tmp_path)
    assert not any(c.value_slots for c in prepared.candidates)
    assert not any(node.is_derived for node in prepared.graph.nodes)


@pytest.mark.parametrize("flag", ["yes", 1, None])
def test_a_flag_that_is_not_a_bool_raises(
    joins_shop_schema: ConnectionSettings, tmp_path: Path, flag: object
) -> None:
    with pytest.raises(ProcessingError, match="with_derived_nodes must be a bool"):
        prepare(joins_shop_schema, tmp_path, with_derived_nodes=flag)


def test_too_many_derived_candidates_is_a_processing_error(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    caps = Caps(3, 1, 1, 1, 10)
    with pytest.raises(ProcessingError, match="over max_candidates"):
        prepare(joins_shop_schema, tmp_path, caps=caps, with_derived_nodes=True)
