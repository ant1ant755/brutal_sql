"""Definition of done for ANT-74 on joins_shop, through answer_question.

The real-model test embeds every joins_shop candidate with all-MiniLM-L6-v2
(about 87,000 sentences, a minute or two on CPU); it always runs. The other
tests use the fake encoder. Never skipped: start the database with
`docker compose up -d`.
"""

import dataclasses
from pathlib import Path

import pytest

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import answer_question, schema_files
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.scoring import EmbeddingCache, Match, MiniLMEncoder
from brutal_sql.scoring.test_embedder import FakeEncoder

pytestmark = pytest.mark.postgres

ANTI_TREE = "customer+orders[orders_customer_id_fkey:anti:customer]"
SMALL_CAPS = Caps(2, 1, 0, 0, MAX_CANDIDATES)


def ask(
    settings: ConnectionSettings,
    folder: Path,
    question: str,
    k: int = 3,
    **options: object,
) -> list[Match]:
    return answer_question(
        settings,
        "joins_shop",
        question,
        k,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        **options,  # type: ignore[arg-type]
    )


def is_customer_anti_orders(match: Match) -> bool:
    """A plain candidate on the customer ANTI orders tree, read from customer."""
    candidate = match.candidate
    return (
        candidate.tree_key == ANTI_TREE
        and not candidate.is_aggregation
        and candidate.candidate_id.endswith("/r:customer")
    )


def test_real_model_ranks_customer_anti_orders_in_the_top_three(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    matches = ask(
        joins_shop_schema,
        tmp_path,
        "customers who never placed an order",
        encoder=MiniLMEncoder(),
    )
    assert len(matches) == 3
    assert any(is_customer_anti_orders(match) for match in matches), [
        match.candidate.candidate_id for match in matches
    ]


def test_question_equal_to_a_sentence_gives_it_first_with_score_one(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    options = {"caps": SMALL_CAPS, "encoder": FakeEncoder()}
    matches = ask(
        joins_shop_schema, tmp_path, "customer not placed orders.", 5, **options
    )
    assert is_customer_anti_orders(matches[0])
    assert matches[0].score == pytest.approx(1.0, abs=1e-6)
    keys = [(-match.score, match.candidate.candidate_id) for match in matches]
    assert keys == sorted(keys)


def test_second_question_reuses_the_saved_files(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    encoder, cache = FakeEncoder(), EmbeddingCache()
    options = {"caps": SMALL_CAPS, "encoder": encoder, "cache": cache}
    first = ask(joins_shop_schema, tmp_path, "customer orders", **options)
    files = schema_files(tmp_path, "joins_shop")
    stamps = [path.stat().st_mtime_ns for path in files]
    encoded = encoder.encoded_count
    second = ask(joins_shop_schema, tmp_path, "customer orders", **options)
    assert second == first
    assert [path.stat().st_mtime_ns for path in files] == stamps
    assert encoder.encoded_count == encoded


def test_other_caps_rebuild_the_candidates_and_the_index(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    ask(joins_shop_schema, tmp_path, "orders", caps=Caps(1, 0, 0, 0, MAX_CANDIDATES),
        encoder=FakeEncoder())  # fmt: skip
    matches = ask(
        joins_shop_schema, tmp_path, "customer not placed orders.", 1,
        caps=SMALL_CAPS, encoder=FakeEncoder(),
    )  # fmt: skip
    assert is_customer_anti_orders(matches[0])


def test_index_of_another_model_is_refused(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    ask(joins_shop_schema, tmp_path, "orders", caps=SMALL_CAPS, encoder=FakeEncoder())
    with pytest.raises(ProcessingError, match="joins_shop.*rebuild the index"):
        ask(joins_shop_schema, tmp_path, "orders", caps=SMALL_CAPS,
            encoder=FakeEncoder("fake-other"))  # fmt: skip


def test_missing_annotations_file_raises(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    with pytest.raises(ProcessingError, match="annotations file"):
        answer_question(
            joins_shop_schema, "joins_shop", "orders",
            annotations_file=tmp_path / "missing.json", work_folder=tmp_path,
            encoder=FakeEncoder(),
        )  # fmt: skip


def test_unknown_schema_raises_without_credentials(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    settings = dataclasses.replace(joins_shop_schema, schema_name="joins_shop")
    with pytest.raises(ProcessingError) as raised:
        answer_question(
            settings, "no_such_schema_ant74", "orders",
            annotations_file=ANNOTATIONS_FILE, work_folder=tmp_path,
            encoder=FakeEncoder(),
        )  # fmt: skip
    text = str(raised.value)
    assert settings.password not in text, "error text shows the password"


def test_invalid_candidates_file_is_refused_not_rebuilt(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    files = schema_files(tmp_path, "joins_shop")
    files.candidates_file.write_text("not json\n")
    with pytest.raises(ProcessingError, match="joins_shop.*not valid JSON"):
        ask(joins_shop_schema, tmp_path, "orders", encoder=FakeEncoder())
    assert files.candidates_file.read_text() == "not json\n"
