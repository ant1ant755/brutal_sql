"""The answer part of the "Ask" page: status, final SQL, rows and why.

The status metric always comes first, and the retrieval matches table is
always the page's first table. Then, by the kind of answer:

- answered, with a chosen version (M5): the final SQL with its bound
  values next to it, its first rows (run as the least-privilege reader),
  the explanation trail, the other top versions (collapsed) and a preview
  of the best retrieval match;
- answered_by_fallback: the fallback's source and note, its SQL, values
  and rows, and the closest matches;
- cannot_answer: the reason and the closest matches as hints, no rows;
- answered with no chosen version (retrieval only): the best match's SQL
  template and a button to run it, or a note that it needs operators.

Every SQL is run through generated_sql (run_answer), never as the admin.
"""

import streamlit as st

from brutal_sql.candidates import Candidate
from brutal_sql.flow.answer_question import (
    ANSWERED,
    ANSWERED_BY_FALLBACK,
    CANNOT_ANSWER,
    Answer,
)
from brutal_sql.scoring import Match
from brutal_sql.ui.aggregation_section import ROW_LIMIT, show_rows
from brutal_sql.ui.ask_query_view import (
    show_hints,
    show_other_versions,
    show_query,
    show_result_rows,
    show_trail,
)
from brutal_sql.ui.generated_sql import preview_rows

NEEDS_RUNTIME_OPERATORS = "needs runtime operators (M5)"
NO_FIT = (
    "No candidate scores high enough: this schema probably cannot "
    "answer the question. The closest matches are listed as hints."
)


def show_answer(result: Answer, schema: str) -> None:
    """Show the answer in the layout of its kind (see the module docstring)."""
    show_status(result)
    if result.chosen is not None:
        show_chosen(result, schema)
    elif result.status == ANSWERED_BY_FALLBACK and result.fallback is not None:
        show_fallback(result, schema)
    elif result.status == CANNOT_ANSWER:
        show_refusal(result)
    else:
        show_matches(result.matches)
        if result.status == ANSWERED and result.matches:
            show_best_match(result.matches[0].candidate, schema)


def show_status(result: Answer) -> None:
    """Show the status, the final score (if any) and the best retrieval score."""
    best = "none" if result.best_score is None else f"{result.best_score:.3f}"
    columns = st.columns(3 if result.chosen is not None else 2)
    columns[0].metric("Status", result.status)
    columns[1].metric("Best score", best)
    if result.chosen is not None:
        columns[2].metric("Final score", f"{result.chosen.score:.3f}")


def show_chosen(result: Answer, schema: str) -> None:
    """Show the chosen version: SQL, values, rows, trail, versions, preview."""
    with st.expander("Retrieval matches", expanded=False):
        show_matches(result.matches)
    show_query("Final SQL", result.chosen.query)
    show_result_rows(schema, result.chosen.query)
    show_trail(result.chosen.trail)
    show_other_versions(result.versions)
    best = result.matches[0].candidate if result.matches else None
    if best is not None and not best.slots:
        with st.expander("Best retrieval match, before the operators"):
            show_best_match(best, schema)


def show_fallback(result: Answer, schema: str) -> None:
    """Show the fallback's answer: who gave it, its SQL, values and rows."""
    fallback = result.fallback
    note = f" {fallback.note}" if fallback.note else ""
    st.info(f"No candidate fits; answered by the fallback ({fallback.source}).{note}")
    if result.reason:
        st.caption(f"Why the operators refused it: {result.reason}")
    show_query("Fallback SQL", fallback.query)
    show_result_rows(schema, fallback.query)
    show_hints(result.hints)
    show_matches(result.matches)


def show_refusal(result: Answer) -> None:
    """Show why the question cannot be answered and the closest hints; no rows."""
    st.warning(f"Cannot answer: {result.reason}" if result.reason else NO_FIT)
    if result.hints:
        show_hints(result.hints)
    show_matches(result.matches)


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
        show_rows(preview_rows(schema, candidate.sql_template))
