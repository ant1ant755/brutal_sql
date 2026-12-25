"""ANT-107: the Fallback hook (FallbackAnswer, NoFallback, ask_fallback)."""

import pytest

from brutal_sql.errors import ProcessingError
from brutal_sql.flow.fallback import (
    Fallback,
    FallbackAnswer,
    NoFallback,
    ask_fallback,
    require_fallback,
)
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.flow.test_answer_question import PREPARED
from brutal_sql.runtime.answer_hints import ClosestMatch, closest_matches
from brutal_sql.runtime.test_answer_hints import FOUR
from brutal_sql.sql import FilledQuery

QUERY = FilledQuery('SELECT "orders"."id" FROM "shop"."orders" AS "orders"')
HINTS = closest_matches(FOUR)


class Answering:
    """A test Fallback that answers and records what it was given."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, PreparedSchema, tuple[ClosestMatch, ...]]] = []

    def handle(
        self,
        question: str,
        schema: PreparedSchema,
        top_matches: tuple[ClosestMatch, ...],
    ) -> FallbackAnswer:
        self.calls.append((question, schema, top_matches))
        return FallbackAnswer(QUERY, "test", "from a test")


class Raising:
    """A test Fallback whose hand-off fails, with a secret in its message."""

    def handle(self, question: str, schema: object, top_matches: object) -> None:
        raise RuntimeError("password=hunter2 refused")


class Wrong:
    """A test Fallback that returns something that is not an answer."""

    def handle(self, question: str, schema: object, top_matches: object) -> str:
        return "SELECT 1"


def test_a_fallback_answer_holds_bound_sql_and_its_source() -> None:
    given = FallbackAnswer(QUERY, "llm")
    assert given.query is QUERY and given.source == "llm" and given.note == ""


@pytest.mark.parametrize(
    ("query", "source", "note", "message"),
    [
        ("SELECT 1", "llm", "", "FilledQuery"),
        (None, "llm", "", "FilledQuery"),
        (QUERY, "", "", "source"),
        (QUERY, "  ", "", "source"),
        (QUERY, None, "", "source"),
        (QUERY, "llm", None, "note"),
    ],
)
def test_a_fallback_answer_refuses_bad_fields(
    query: object, source: object, note: object, message: str
) -> None:
    with pytest.raises(ProcessingError, match=message):
        FallbackAnswer(query, source, note)  # type: ignore[arg-type]


def test_no_fallback_returns_nothing() -> None:
    assert NoFallback().handle("what is the weather", PREPARED, HINTS) is None
    assert isinstance(NoFallback(), Fallback)


def test_require_fallback_defaults_to_no_fallback() -> None:
    assert isinstance(require_fallback(None), NoFallback)
    answering = Answering()
    assert require_fallback(answering) is answering


@pytest.mark.parametrize("fallback", ["llm", 3, object(), NoFallback])
def test_require_fallback_refuses_what_is_not_a_fallback(fallback: object) -> None:
    with pytest.raises(ProcessingError, match="must be a Fallback"):
        require_fallback(fallback)


def test_ask_fallback_passes_question_schema_and_hints() -> None:
    answering = Answering()
    given = ask_fallback(answering, "what is the weather", PREPARED, list(HINTS))
    assert given == FallbackAnswer(QUERY, "test", "from a test")
    assert answering.calls == [("what is the weather", PREPARED, HINTS)]


def test_ask_fallback_of_no_fallback_is_none() -> None:
    assert ask_fallback(NoFallback(), "q", PREPARED, HINTS) is None
    assert ask_fallback(None, "q", PREPARED, ()) is None  # type: ignore[arg-type]


def test_a_failing_fallback_is_an_error_that_does_not_repeat_its_message() -> None:
    with pytest.raises(ProcessingError, match="Raising failed: RuntimeError") as error:
        ask_fallback(Raising(), "q", PREPARED, HINTS)
    assert isinstance(error.value.__cause__, RuntimeError)
    assert "hunter2" not in str(
        error.value
    ), "the fallback's own text may hold a secret"


def test_a_fallback_returning_no_answer_type_is_an_error() -> None:
    with pytest.raises(ProcessingError, match="FallbackAnswer or None, got str"):
        ask_fallback(Wrong(), "q", PREPARED, HINTS)


@pytest.mark.parametrize("top_matches", [None, "hints", [1], [FOUR[0]]])
def test_ask_fallback_refuses_bad_top_matches(top_matches: object) -> None:
    with pytest.raises(ProcessingError, match="ClosestMatch"):
        ask_fallback(NoFallback(), "q", PREPARED, top_matches)  # type: ignore[arg-type]


def test_ask_fallback_refuses_what_is_not_a_fallback() -> None:
    with pytest.raises(ProcessingError, match="must be a Fallback"):
        ask_fallback("llm", "q", PREPARED, HINTS)  # type: ignore[arg-type]
