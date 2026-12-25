"""AppTest tests for the Ask page's M5 answer, with the flow and runs faked.

The answer is a hand-built Answer; generated SQL is run by a fake
run_answer, or stopped before it connects (no read-only user), so no
database is needed.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from brutal_sql.db.read_only_query import QueryRows, QueryTimeoutError
from brutal_sql.db.read_only_settings import READ_ONLY_USER_KEY
from brutal_sql.flow.answer_question import (
    ANSWERED,
    ANSWERED_BY_FALLBACK,
    CANNOT_ANSWER,
    Answer,
)
from brutal_sql.flow.fallback import FallbackAnswer
from brutal_sql.runtime.answer import ChosenVersion
from brutal_sql.runtime.answer_hints import ClosestMatch
from brutal_sql.scoring import Match
from brutal_sql.sql import FilledQuery
from brutal_sql.ui import aggregation_section, generated_sql
from brutal_sql.ui.test_aggregation_section import (  # noqa: F401 (fixture)
    choose_tree,
    roled_loading,
)
from brutal_sql.ui.test_ask_page import (  # noqa: F401 (work_folder fixture)
    PLAIN,
    RUN_TIMEOUT,
    WITH_SLOT,
    ask,
    fake_flow,
    open_page,
    work_folder,
)
from brutal_sql.ui.test_ask_query_view import TOP_N, scored
from brutal_sql.ui.test_generated_sql import (  # noqa: F401 (no_reader fixture)
    RecordingRunner,
    no_reader,
)
from brutal_sql.ui.test_join_trees_page import open_page as open_join_page
from brutal_sql.ui.test_join_trees_page import submit

QUERY = FilledQuery(
    'SELECT "orders"."id" FROM "shop"."orders" AS "orders" '
    'WHERE "orders"."total_amount" > %(value1)s',
    {"value1": 7},
)
ROWS = QueryRows(("id", "id"), ((10, 1), (11, 2)))
MATCHES = [Match(PLAIN, 0.6, 1), Match(WITH_SLOT, 0.5, 2)]
CHOSEN = Answer(
    ANSWERED,
    MATCHES,
    ChosenVersion(scored(0.84).version, 0.84, QUERY, TOP_N),
    (scored(0.84), scored(0.7), scored(0.6)),
)
HINTS = tuple(
    ClosestMatch(f"customer placed orders {n}.", 0.4 - n / 100, TOP_N) for n in range(3)
)
REFUSED = Answer(
    CANNOT_ANSWER, MATCHES, hints=HINTS, reason="no candidate above 0.3 (best 0.08)"
)
BY_FALLBACK = Answer(
    ANSWERED_BY_FALLBACK,
    MATCHES,
    hints=HINTS,
    reason="no candidate above 0.3 (best 0.08)",
    fallback=FallbackAnswer(QUERY, "person", "checked by hand"),
)


def asked(monkeypatch: pytest.MonkeyPatch, result: Answer) -> AppTest:
    """The page after asking, with the flow answering result."""
    fake_flow(monkeypatch, result)
    return ask(open_page(), "orders over 7")


def texts(page: AppTest) -> list[str]:
    return [element.value for element in page.text]


def test_a_chosen_answer_shows_sql_values_rows_and_trail(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path  # noqa: F811
) -> None:
    runner = RecordingRunner(ROWS)
    monkeypatch.setattr(generated_sql, "run_answer", runner)
    page = asked(monkeypatch, CHOSEN)
    assert page.metric[0].value == ANSWERED and page.metric[2].value == "0.840"
    assert page.code[0].value == QUERY.sql and "7" not in QUERY.sql
    tables = [table.value.to_dict("records") for table in page.table]
    assert tables[0][0]["Sentence"] == PLAIN.sentence, "matches come first"
    assert tables[1] == [{"Placeholder": "%(value1)s", "Value": "7"}]
    assert tables[2] == [{"id (1)": 10, "id (2)": 1}, {"id (1)": 11, "id (2)": 2}]
    assert [row["Rank"] for row in tables[3]] == [2, 3]
    assert texts(page)[0].startswith("1. base:") and len(texts(page)) == 3
    assert runner.calls[0][1] == QUERY and runner.calls[0][2]["row_limit"] == 50
    assert not page.error and not page.exception and not page.dataframe


def test_the_best_match_preview_runs_as_the_reader(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path  # noqa: F811
) -> None:
    runner = RecordingRunner(QueryRows(("name",), (("Alice",),)))
    monkeypatch.setattr(generated_sql, "run_answer", runner)
    page = asked(monkeypatch, CHOSEN)
    page.button(key="ask_run").click()
    page = page.run(timeout=RUN_TIMEOUT)
    assert runner.calls[-1][1] == FilledQuery(PLAIN.sql_template)
    assert len(page.dataframe) == 1 and not page.error and not page.exception


def test_a_timeout_shows_the_error_and_keeps_the_trail(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path  # noqa: F811
) -> None:
    def time_out(schema: str, query: FilledQuery, **options: object) -> None:
        raise QueryTimeoutError("the query on h:1/d was stopped after the 10 s")

    monkeypatch.setattr(generated_sql, "run_answer", time_out)
    page = asked(monkeypatch, CHOSEN)
    assert page.error[0].value == (
        "The query failed: the query on h:1/d was stopped after the 10 s"
    )
    assert not page.exception and len(texts(page)) == 3
    assert len(page.table) == 3, "matches, values and versions; no result rows"


def test_no_reader_shows_the_setup_error_not_rows(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path, no_reader: Path  # noqa: F811
) -> None:
    page = asked(monkeypatch, CHOSEN)
    message = page.error[0].value
    assert message.startswith("The query failed: answers run only as")
    assert READ_ONLY_USER_KEY in message and not page.exception
    assert len(page.table) == 3


def test_cannot_answer_shows_the_reason_and_three_hints(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path  # noqa: F811
) -> None:
    page = asked(monkeypatch, REFUSED)
    assert page.metric[0].value == CANNOT_ANSWER
    assert page.warning[0].value == "Cannot answer: " + REFUSED.reason
    assert "Closest 3 matches" in [header.value for header in page.subheader]
    hint_lines = [line for line in texts(page)[0].splitlines() if line[0].isdigit()]
    assert [line[:2] for line in hint_lines] == ["1.", "2.", "3."]
    assert not page.code and not page.error and not page.dataframe
    assert not [button for button in page.button if button.key == "ask_run"]
    assert len(page.table) == 1 and len(page.table[0].value) == 2


def test_a_fallback_answer_shows_its_source_sql_and_rows(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path  # noqa: F811
) -> None:
    monkeypatch.setattr(generated_sql, "run_answer", RecordingRunner(ROWS))
    page = asked(monkeypatch, BY_FALLBACK)
    assert page.metric[0].value == ANSWERED_BY_FALLBACK
    assert "fallback (person). checked by hand" in page.info[0].value
    assert page.code[0].value == QUERY.sql and len(page.table) == 3
    assert not page.error and not page.exception


def test_join_trees_run_query_shows_the_setup_error_without_a_reader(
    roled_loading: None, no_reader: Path  # noqa: F811
) -> None:
    page = choose_tree(submit(open_join_page(), "shop", max_tables=2), 0)
    page.button(key="agg_run").click()
    page = page.run(timeout=RUN_TIMEOUT)
    assert page.error[0].value.startswith("The query failed: answers run only as")
    assert not page.dataframe and not page.exception


def test_join_trees_run_query_goes_through_run_answer(
    roled_loading: None, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    runner = RecordingRunner(QueryRows(("total",), ((3,),)))
    monkeypatch.setattr(generated_sql, "run_answer", runner)
    page = choose_tree(submit(open_join_page(), "shop", max_tables=2), 0)
    page.button(key="agg_run").click()
    page = page.run(timeout=RUN_TIMEOUT)
    assert len(runner.calls) == 1 and runner.calls[0][2]["row_limit"] == 20
    assert runner.calls[0][1].parameters == {}
    assert len(page.dataframe) == 1 and not page.error
    assert aggregation_section.ROW_LIMIT == generated_sql.PREVIEW_ROW_LIMIT
