"""The answer part of the "Ask" page: status, top matches and the best match.

The status (answered or cannot_answer) and the best score come first, then
a table of the matches: rank, score, sentence and SQL template. When the
question is answered, the best match's SQL is shown; if it has no open
slots a button runs it and shows its first rows, and if it has {aggN} slots
it says it needs runtime operators (M5) instead.
"""

import streamlit as st

from brutal_sql.candidates import Candidate
from brutal_sql.flow.answer_question import ANSWERED, Answer
from brutal_sql.scoring import Match
from brutal_sql.ui.aggregation_section import query_rows, show_rows

ROW_LIMIT = 20
NEEDS_RUNTIME_OPERATORS = "needs runtime operators (M5)"


def show_answer(result: Answer, schema: str) -> None:
    """Show the status, the matches and (when answered) the best match."""
    show_status(result)
    show_matches(result.matches)
    if result.status == ANSWERED and result.matches:
        show_best_match(result.matches[0].candidate, schema)


def show_status(result: Answer) -> None:
    """Show the status and the best score, with a word on what they mean."""
    best = "none" if result.best_score is None else f"{result.best_score:.3f}"
    left, right = st.columns(2)
    left.metric("Status", result.status)
    right.metric("Best score", best)
    if result.status != ANSWERED:
        st.warning(
            "No candidate scores high enough: this schema probably cannot "
            "answer the question. The closest matches are listed as hints."
        )


def show_matches(matches: list[Match]) -> None:
    """Show the matches as a table: rank, score, sentence, SQL template, note."""
    st.subheader(f"Top {len(matches)} matches")
    st.table([match_row(match) for match in matches])


def match_row(match: Match) -> dict[str, str | int]:
    """Return one table row of a match; the SQL template on one line."""
    candidate = match.candidate
    return {
        "Rank": match.rank,
        "Score": f"{match.score:.3f}",
        "Sentence": candidate.sentence,
        "SQL template": " ".join(candidate.sql_template.split()),
        "Note": NEEDS_RUNTIME_OPERATORS if candidate.slots else "",
    }


def show_best_match(candidate: Candidate, schema: str) -> None:
    """Show the best match's SQL; run it, or say it needs runtime operators."""
    st.subheader("Best match")
    st.write(candidate.sentence)
    st.code(candidate.sql_template, language="sql")
    if candidate.slots:
        st.info(
            f"This match {NEEDS_RUNTIME_OPERATORS}: its slots "
            f"({', '.join(candidate.slots)}) are filled once the question "
            "picks the functions."
        )
        return
    if st.button(f"Run best match (first {ROW_LIMIT} rows)", key="ask_run"):
        sql = f"SELECT * FROM ({candidate.sql_template}) AS q LIMIT {ROW_LIMIT}"
        show_rows(query_rows(schema, sql))
