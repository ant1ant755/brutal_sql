"""Unit tests for answer_question's input checks (ANT-74); no database needed.

Bad input is refused before any connection is made, so these settings point
at a port where nothing listens.
"""

from pathlib import Path

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import DEFAULT_CAPS, answer_question, schema_files
from brutal_sql.scoring.test_embedder import FakeEncoder

NOWHERE = ConnectionSettings("127.0.0.1", 1, "no_database", "no_schema")


def ask(question: object, k: object = 3, settings: object = NOWHERE) -> None:
    answer_question(
        settings,  # type: ignore[arg-type]
        "shop",
        question,  # type: ignore[arg-type]
        k,  # type: ignore[arg-type]
        annotations_file=Path("missing.json"),
        work_folder=Path("unused"),
        encoder=FakeEncoder(),
    )


@pytest.mark.parametrize("question", ["", "  ", None])
def test_empty_question_is_refused_before_any_database_work(question: object) -> None:
    with pytest.raises(ProcessingError, match="question must be a non-empty string"):
        ask(question)


@pytest.mark.parametrize("k", [0, -2, False, 2.0])
def test_k_below_one_is_refused_before_any_database_work(k: object) -> None:
    with pytest.raises(ProcessingError, match="k must be an integer of at least 1"):
        ask("customers who never placed an order", k)


def test_settings_of_the_wrong_type_are_refused() -> None:
    with pytest.raises(ProcessingError, match="ConnectionSettings"):
        ask("orders", settings="postgresql://somewhere")


def test_schema_files_are_named_after_the_schema(tmp_path: Path) -> None:
    files = schema_files(tmp_path, "joins_shop")
    assert files.candidates_file == tmp_path / "joins_shop.candidates.jsonl"
    assert files.index_file == tmp_path / "joins_shop.index.json"


@pytest.mark.parametrize("schema", ["", " ", "../shop", "a/b", ".hidden", None])
def test_schema_that_is_not_a_plain_name_is_refused(
    schema: object, tmp_path: Path
) -> None:
    with pytest.raises(ProcessingError, match="schema"):
        schema_files(tmp_path, schema)  # type: ignore[arg-type]


def test_default_caps_are_five_two_two_two() -> None:
    assert tuple(DEFAULT_CAPS)[:4] == (5, 2, 2, 2)
