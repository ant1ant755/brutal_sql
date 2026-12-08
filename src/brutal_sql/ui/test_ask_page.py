"""AppTest UI tests for the "Ask" page, with preparing and answering faked."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from brutal_sql.candidates import Candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import ANSWERED, CANNOT_ANSWER, Answer
from brutal_sql.scoring import MINILM_MODEL_NAME, Match, MiniLMEncoder
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.ui import ask_page, ask_results

PAGE_PATH = Path(__file__).parents[1] / "pages" / "2_Ask.py"
SETTINGS = ConnectionSettings(
    host="127.0.0.1", port=5432, database="db", schema_name="shop"
)
RUN_TIMEOUT = 30
PLAIN = Candidate(
    "customer/v0/r:customer",
    "customers with their names.",
    'SELECT "customer"."name"\nFROM "shop"."customer" AS "customer"',
    (),
    "customer",
    "",
    ("customer.name",),
)
WITH_SLOT = Candidate(
    "orders/s1/r:orders",
    "the total amount of orders.",
    'SELECT {agg1}("orders"."total_amount") AS agg1\nFROM "shop"."orders"',
    ("agg1",),
    "orders",
    "orders/s1",
    ("agg1",),
)


class FakeFlow:
    """Records prepare calls and returns a set answer."""

    def __init__(self, result: Answer) -> None:
        self.result = result
        self.prepared: list[tuple] = []
        self.questions: list[str] = []

    def prepare(
        self, settings: ConnectionSettings, schema: str, **options: object
    ) -> str:
        self.prepared.append((schema, options["work_folder"], options["caps"]))
        return "prepared"

    def answer(
        self, prepared: object, question: str, k: int, **options: object
    ) -> Answer:
        self.questions.append(question)
        return self.result


def answer_of(status: str, *candidates: Candidate) -> Answer:
    """An Answer with one match per candidate, scores going down from 0.9."""
    matches = [
        Match(candidate, 0.9 - rank / 10, rank)
        for rank, candidate in enumerate(candidates, start=1)
    ]
    return Answer(status, matches)


@pytest.fixture
def work_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point the default work folder at a temporary path."""
    folder = tmp_path / "work"
    monkeypatch.setattr(ask_page, "DEFAULT_WORK_FOLDER", folder)
    monkeypatch.setattr(ask_page, "load_encoder", FakeEncoder)
    monkeypatch.setattr(
        ask_page, "connection_settings_from_environment", lambda schema: SETTINGS
    )
    return folder


def fake_flow(monkeypatch: pytest.MonkeyPatch, result: Answer) -> FakeFlow:
    """Fake prepare_schema and answer on the page."""
    flow = FakeFlow(result)
    monkeypatch.setattr(ask_page, "prepare_schema", flow.prepare)
    monkeypatch.setattr(ask_page, "answer", flow.answer)
    return flow


def open_page() -> AppTest:
    """Run the page once and return it."""
    return AppTest.from_file(str(PAGE_PATH)).run(timeout=RUN_TIMEOUT)


def ask(
    page: AppTest, question: str, schema: str = "shop", annotations: str = "a.json"
) -> AppTest:
    """Fill in the inputs, press "Ask" and rerun."""
    page.text_input(key="ask_schema").input(schema)
    page.text_input(key="ask_annotations").input(annotations)
    page.text_input(key="ask_question").input(question)
    page.button(key="ask").click()
    return page.run(timeout=RUN_TIMEOUT)


def table_rows(page: AppTest) -> list[dict]:
    return page.table[0].value.to_dict("records")


def test_page_shows_its_title_and_inputs_without_errors() -> None:
    page = open_page()
    assert page.title[0].value == ask_page.PAGE_TITLE
    assert page.number_input(key="ask_max_tables").value == 3
    assert page.number_input(key="ask_min_score").value == pytest.approx(0.3)
    assert not page.exception and not page.error and not page.table


def test_nothing_runs_until_ask_is_pressed(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path
) -> None:
    flow = fake_flow(monkeypatch, answer_of(ANSWERED, PLAIN))
    page = open_page()
    page.text_input(key="ask_question").input("customers").run(timeout=RUN_TIMEOUT)
    assert flow.prepared == [] and not page.table


@pytest.mark.parametrize(
    "schema, annotations, question, message",
    [
        (" ", "a.json", "customers", "Enter a schema name."),
        ("shop", "", "customers", "Enter an annotations file."),
        ("shop", "a.json", "   ", "Enter a question."),
    ],
)
def test_a_blank_input_asks_for_it(
    monkeypatch: pytest.MonkeyPatch,
    work_folder: Path,
    schema: str,
    annotations: str,
    question: str,
    message: str,
) -> None:
    flow = fake_flow(monkeypatch, answer_of(ANSWERED, PLAIN))
    page = ask(open_page(), question, schema, annotations)
    assert page.info[0].value == message
    assert flow.prepared == [] and not page.table and not page.exception


def test_an_answer_shows_status_matches_and_best_sql(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path
) -> None:
    fake_flow(monkeypatch, answer_of(ANSWERED, PLAIN, WITH_SLOT))
    page = ask(open_page(), "customers")
    assert page.metric[0].value == ANSWERED
    rows = table_rows(page)
    assert [row["Rank"] for row in rows] == [1, 2]
    assert rows[0]["Sentence"] == PLAIN.sentence
    assert rows[0]["Note"] == "" and rows[1]["Note"] == "needs runtime operators (M5)"
    assert page.code[0].value == PLAIN.sql_template
    assert page.button(key="ask_run") is not None
    assert not page.error and not page.exception


def test_a_best_match_with_slots_is_not_run(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path
) -> None:
    fake_flow(monkeypatch, answer_of(ANSWERED, WITH_SLOT, PLAIN))
    page = ask(open_page(), "total amount of orders")
    assert "needs runtime operators (M5)" in page.info[0].value
    assert not [button for button in page.button if button.key == "ask_run"]


def test_cannot_answer_lists_matches_without_a_run_button(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path
) -> None:
    fake_flow(monkeypatch, answer_of(CANNOT_ANSWER, PLAIN))
    page = ask(open_page(), "what is the weather today")
    assert page.metric[0].value == CANNOT_ANSWER
    assert len(table_rows(page)) == 1 and page.warning
    assert not page.code and not page.error


def test_two_questions_prepare_the_schema_once(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path
) -> None:
    flow = fake_flow(monkeypatch, answer_of(ANSWERED, PLAIN))
    page = ask(open_page(), "customers")
    page = ask(page, "customer names")
    assert flow.questions == ["customers", "customer names"]
    assert len(flow.prepared) == 1 and flow.prepared[0][1] == work_folder
    assert work_folder.is_dir()


def test_other_caps_prepare_again(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path
) -> None:
    flow = fake_flow(monkeypatch, answer_of(ANSWERED, PLAIN))
    page = ask(open_page(), "customers")
    page.number_input(key="ask_max_tables").set_value(2)
    ask(page, "customers")
    assert [caps.max_tables for _, _, caps in flow.prepared] == [3, 2]


def test_a_processing_error_is_shown_not_raised(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path
) -> None:
    def fail(settings: ConnectionSettings, schema: str, **options: object) -> None:
        raise ProcessingError("schema 'nope' not found in the database")

    monkeypatch.setattr(ask_page, "prepare_schema", fail)
    page = ask(open_page(), "customers", schema="nope")
    assert page.error[0].value == "schema 'nope' not found in the database"
    assert not page.exception and not page.table


def test_a_missing_work_folder_is_an_error(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path, tmp_path: Path
) -> None:
    monkeypatch.setattr(ask_page, "answer", FakeFlow(answer_of(ANSWERED)).answer)
    page = open_page()
    page.text_input(key="ask_work_folder").input(str(tmp_path / "missing"))
    page = ask(page, "customers")
    assert "is not a folder" in page.error[0].value
    assert not page.exception


def test_match_row_puts_the_sql_on_one_line() -> None:
    row = ask_results.match_row(Match(PLAIN, 0.5, 1))
    assert row["SQL template"] == (
        'SELECT "customer"."name" FROM "shop"."customer" AS "customer"'
    )
    assert row["Score"] == "0.500" and row["Note"] == ""


def test_missing_input_is_none_when_all_are_filled() -> None:
    inputs = ask_page.AskInputs("shop", "a.json", "", None, 0.3, "customers")
    assert ask_page.missing_input(inputs) is None
    assert ask_page.missing_input(inputs._replace(question="")) == "Enter a question."


def test_load_encoder_is_made_once_and_is_minilm() -> None:
    encoder = ask_page.load_encoder()
    assert isinstance(encoder, MiniLMEncoder) and encoder.model_name == (
        MINILM_MODEL_NAME
    )
    assert ask_page.load_encoder() is encoder


def test_work_folder_of_creates_only_the_default(
    work_folder: Path, tmp_path: Path
) -> None:
    assert ask_page.work_folder_of("") == work_folder and work_folder.is_dir()
    missing = tmp_path / "custom"
    assert ask_page.work_folder_of(str(missing)) == missing
    assert not missing.exists()


def test_minimum_score_is_shown_with_two_decimals() -> None:
    assert open_page().number_input(key="ask_min_score").format == "%.2f"
