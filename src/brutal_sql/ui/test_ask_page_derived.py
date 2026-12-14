"""AppTest UI tests for the Ask page's derived-node checkbox (ANT-117)."""

from pathlib import Path

import pytest

from brutal_sql.candidates import value_slot_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED, Answer
from brutal_sql.graph import JoinType
from brutal_sql.sentences.test_derived import GRAPH, one_edge_tree
from brutal_sql.ui import ask_page
from brutal_sql.ui.test_ask_page import (  # noqa: F401 (work_folder fixture)
    PLAIN,
    answer_of,
    ask,
    open_page,
    work_folder,
)

MORE_THAN = value_slot_candidates(
    GRAPH, one_edge_tree(GRAPH, "orders_by_customer", JoinType.SEMI)
)[0]


class DerivedFlow:
    """Records each prepare call's with_derived_nodes and returns a set answer."""

    def __init__(self, result: Answer) -> None:
        self.result = result
        self.derived: list[object] = []

    def prepare(
        self, settings: ConnectionSettings, schema: str, **options: object
    ) -> str:
        self.derived.append(options.get("with_derived_nodes"))
        return "prepared"

    def answer(self, prepared: object, question: str, k: int, **options: object):
        return self.result


def derived_flow(monkeypatch: pytest.MonkeyPatch, result: Answer) -> DerivedFlow:
    """Fake prepare_schema and answer on the page."""
    flow = DerivedFlow(result)
    monkeypatch.setattr(ask_page, "prepare_schema", flow.prepare)
    monkeypatch.setattr(ask_page, "answer", flow.answer)
    return flow


def test_the_checkbox_is_off_by_default() -> None:
    page = open_page()
    box = page.checkbox(key="ask_derived")
    assert box.value is False and box.label == ask_page.DERIVED_LABEL


def test_default_run_does_not_include_derived_nodes(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path  # noqa: F811
) -> None:
    flow = derived_flow(monkeypatch, answer_of(ANSWERED, PLAIN))
    ask(open_page(), "customers")
    assert flow.derived == [False]


def test_checking_the_box_prepares_with_derived_nodes_again(
    monkeypatch: pytest.MonkeyPatch, work_folder: Path  # noqa: F811
) -> None:
    flow = derived_flow(monkeypatch, answer_of(ANSWERED, MORE_THAN))
    page = ask(open_page(), "customers with more than 3 orders")
    page.checkbox(key="ask_derived").check()
    page = ask(page, "customers with more than 3 orders")
    assert flow.derived == [False, True]
    assert page.table[0].value.to_dict("records")[0]["Sentence"] == MORE_THAN.sentence
    assert "needs runtime operators (M5)" in page.info[0].value
    assert not [button for button in page.button if button.key == "ask_run"]
    assert not page.exception and not page.error


def test_cache_key_tells_the_runs_apart() -> None:
    settings = ConnectionSettings(host="h", port=1, database="d", schema_name="s")
    default = ask_page.AskInputs("s", "missing.json", "", None, 0.3, "q")
    derived = default._replace(derived=True)
    assert default.derived is False
    assert ask_page.cache_key(default, settings) != ask_page.cache_key(
        derived, settings
    )
