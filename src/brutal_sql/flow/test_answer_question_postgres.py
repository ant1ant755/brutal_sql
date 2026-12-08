"""Definition of done for ANT-74 on joins_shop, through answer_question.

The real-model test embeds every joins_shop candidate with all-MiniLM-L6-v2
(about 87,000 sentences, a minute or two on CPU); it always runs. The other
tests use the fake encoder. Never skipped: start the database with
`docker compose up -d`.
"""

from pathlib import Path

import pytest

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import ANSWERED, Answer, answer_question
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.scoring import Match, MiniLMEncoder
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
) -> Answer:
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
    question = "customers who never placed an order"
    result = ask(joins_shop_schema, tmp_path, question, encoder=MiniLMEncoder())
    assert result.status == ANSWERED
    assert len(result.matches) == 3
    assert any(is_customer_anti_orders(match) for match in result.matches), [
        match.candidate.candidate_id for match in result.matches
    ]


def test_question_equal_to_a_sentence_gives_it_first_with_score_one(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    options = {"caps": SMALL_CAPS, "encoder": FakeEncoder()}
    question = "customer not placed orders."
    matches = ask(joins_shop_schema, tmp_path, question, 5, **options).matches
    assert is_customer_anti_orders(matches[0])
    assert matches[0].score == pytest.approx(1.0, abs=1e-6)
    keys = [(-match.score, match.candidate.candidate_id) for match in matches]
    assert keys == sorted(keys)


def test_unknown_schema_raises_without_credentials(
    joins_shop_schema: ConnectionSettings, tmp_path: Path
) -> None:
    with pytest.raises(ProcessingError) as raised:
        answer_question(
            joins_shop_schema,
            "no_such_schema_ant74",
            "orders",
            annotations_file=ANNOTATIONS_FILE,
            work_folder=tmp_path,
            encoder=FakeEncoder(),
        )
    text = str(raised.value).replace(joins_shop_schema.describe_database(), "")
    assert joins_shop_schema.password not in text, "error text shows the password"
    assert joins_shop_schema.username not in text, "error text shows the username"
