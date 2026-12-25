"""The "Ask" page: type a question about a schema and get its SQL back.

Pick a schema, its annotations file, a work folder and the caps, type a
question and press "Ask". The first question on a schema prepares it (its
candidates and embedding index are loaded from the work folder, or built
and saved there), with a progress message; later questions reuse the
prepared schema kept in the session, and the sentence model is loaded once
per server process. "Include derived nodes..." (off by default) prepares
the schema with its derived nodes instead (ANT-117), so summaries,
"more than N" filters and recursive queries can be found too; they have
their own files in the work folder. The question is answered with the
operators (answer_with_operators: retrieval, operator pipeline,
re-scoring). The answer (see ask_results) shows the status, the final SQL
with its bound values, its rows (run as the least-privilege reader), the
explanation trail, or the reason and closest hints when it cannot be
answered. Errors name a database only by host, port and name.
"""

import logging
from pathlib import Path
from typing import NamedTuple

import streamlit as st

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.environment import connection_settings_from_environment
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import Answer, answer_with_operators
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.scoring import (
    DEFAULT_MIN_SCORE,
    DEFAULT_TOP_K,
    EmbeddingCache,
    MiniLMEncoder,
    SentenceEncoder,
)
from brutal_sql.ui.ask_results import show_answer

logger = logging.getLogger(__name__)

answer = answer_with_operators
"""How the page answers a question: retrieval, the operators, re-scoring (M5)."""

PAGE_TITLE = "Ask"
DEFAULT_WORK_FOLDER = Path(__file__).resolve().parents[3] / ".brutal_sql_work"
"""Where candidates and indexes are kept when no work folder is given."""

CAP_INPUTS = (
    ("max_tables", 1, 5, 3),
    ("max_attrs", 0, 2, 1),
    ("max_groupby", 0, 2, 1),
    ("max_aggs", 0, 2, 1),
)
"""Each cap's input: name, lowest, highest and default value (kept small)."""

PREPARING = (
    "Preparing schema {schema!r}: building its candidates and embedding index "
    "on first use. This can take a few minutes."
)
DERIVED_LABEL = "Include derived nodes, value filters and recursive queries"
DERIVED_HELP = (
    "Also find summaries (number of orders per customer), 'more than N' "
    "filters and 'everyone under X' queries. Builds more candidates: keep "
    "max_tables at 4 or less."
)


class AskInputs(NamedTuple):
    """What the page was asked: the schema, its files, caps and the question."""

    schema: str
    annotations: str
    work_folder: str
    caps: Caps
    min_score: float
    question: str
    derived: bool = False


def read_caps() -> Caps:
    """Draw the cap inputs in an expander and return them as Caps."""
    with st.expander("Caps (candidates built per schema)"):
        values = [
            int(st.number_input(name, low, high, default, key=f"ask_{name}"))
            for name, low, high, default in CAP_INPUTS
        ]
    return Caps(*values, MAX_CANDIDATES)


def read_min_score() -> float:
    """Draw the minimum score input (0 to 1, two decimals) and return it."""
    min_score = st.number_input(
        "Minimum score",
        0.0,
        1.0,
        DEFAULT_MIN_SCORE,
        0.05,
        format="%.2f",
        key="ask_min_score",
    )
    return float(min_score)


def read_inputs() -> tuple[AskInputs, bool]:
    """Draw the inputs; return them (stripped) and whether "Ask" was pressed."""
    schema = st.text_input("Schema name", key="ask_schema")
    annotations = st.text_input("Annotations file (JSON path)", key="ask_annotations")
    work_folder = st.text_input(
        "Work folder (optional; default .brutal_sql_work in the project folder)",
        key="ask_work_folder",
    )
    caps = read_caps()
    derived = st.checkbox(DERIVED_LABEL, key="ask_derived", help=DERIVED_HELP)
    min_score = read_min_score()
    question = st.text_input("Question", key="ask_question")
    go = st.button("Ask", key="ask")
    texts = (schema, annotations, work_folder)
    stripped = (text.strip() for text in texts)
    inputs = AskInputs(
        *stripped, caps, float(min_score), question.strip(), bool(derived)
    )
    return inputs, go


def missing_input(inputs: AskInputs) -> str | None:
    """Return what to ask for when a required input is blank, else None."""
    required = (
        (inputs.schema, "Enter a schema name."),
        (inputs.annotations, "Enter an annotations file."),
        (inputs.question, "Enter a question."),
    )
    return next((message for value, message in required if not value), None)


@st.cache_resource(show_spinner=False)
def load_encoder() -> SentenceEncoder:
    """Return the sentence model, made once per server process."""
    return MiniLMEncoder()


def work_folder_of(text: str) -> Path:
    """Return the folder typed in, or the default one (created if missing).

    Raises ProcessingError if the default folder cannot be created (e.g. a
    file has its name, or there is no permission).
    """
    if text:
        return Path(text)
    try:
        DEFAULT_WORK_FOLDER.mkdir(exist_ok=True)
    except OSError as error:
        raise ProcessingError(
            f"cannot create work folder {DEFAULT_WORK_FOLDER}: {error.strerror}"
        ) from error
    return DEFAULT_WORK_FOLDER


def cache_key(inputs: AskInputs, settings: ConnectionSettings) -> tuple:
    """Return what a kept prepared schema must match to be reused.

    It covers the database (host:port/database only, never credentials),
    the schema, the annotations file and when it last changed, the work
    folder, the caps and whether derived nodes are included.
    """
    annotations = Path(inputs.annotations)
    changed = annotations.stat().st_mtime_ns if annotations.is_file() else None
    return (
        settings.describe_database(),
        inputs.schema,
        inputs.annotations,
        changed,
        inputs.work_folder,
        inputs.caps,
        inputs.derived,
    )


def prepared_schema_for(inputs: AskInputs) -> PreparedSchema:
    """Return the prepared schema of inputs, preparing it on first use.

    The session keeps the last prepared schema, so asking again on the same
    database, schema, files, caps and derived choice (see cache_key) never rebuilds or
    reloads it. Raises ProcessingError if the schema cannot be prepared.
    """
    settings = connection_settings_from_environment(inputs.schema)
    key = cache_key(inputs, settings)
    kept = st.session_state.get("ask_prepared")
    if kept is not None and kept[0] == key:
        return kept[1]
    with st.spinner(PREPARING.format(schema=inputs.schema)):
        prepared = prepare_schema(
            settings,
            inputs.schema,
            annotations_file=Path(inputs.annotations),
            work_folder=work_folder_of(inputs.work_folder),
            caps=inputs.caps,
            encoder=load_encoder(),
            cache=EmbeddingCache(),
            with_derived_nodes=inputs.derived,
        )
    st.session_state["ask_prepared"] = (key, prepared)
    return prepared


def ask(inputs: AskInputs) -> Answer | None:
    """Return the answer to the question, or show the error and return None."""
    try:
        prepared = prepared_schema_for(inputs)
        with st.spinner("Matching the question..."):
            return answer(
                prepared, inputs.question, DEFAULT_TOP_K, min_score=inputs.min_score
            )
    except ProcessingError as error:
        logger.warning(
            "Ask page could not answer on schema %r: %s", inputs.schema, error
        )
        st.error(str(error))
        return None


def render_ask_page() -> None:
    """Render the page."""
    st.title(PAGE_TITLE)
    inputs, go = read_inputs()
    if go:
        st.session_state["ask_inputs"] = inputs
    if "ask_inputs" not in st.session_state:
        return
    inputs = st.session_state["ask_inputs"]
    message = missing_input(inputs)
    if message is not None:
        st.info(message)
        return
    result = ask(inputs)
    if result is not None:
        show_answer(result, inputs.schema)
