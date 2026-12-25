"""Parts of the "Ask" answer: the final SQL, its rows, trail, versions and hints.

The SQL is shown with its placeholders, and the bound values sit next to
it in their own table: a value is never pasted into the SQL. The rows come
from generated_sql.run_generated, so they are read as the least-privilege
reader. The trail and the hints are plain text, so no question word is
read as markdown.
"""

from collections.abc import Sequence
from typing import Any

import streamlit as st

from brutal_sql.runtime.answer import ScoredVersion
from brutal_sql.runtime.answer_hints import ClosestMatch
from brutal_sql.runtime.answer_trail import Trail
from brutal_sql.sql import FilledQuery
from brutal_sql.ui.generated_sql import ANSWER_ROW_LIMIT, records_of, run_generated

OTHER_VERSION_COUNT = 5
"""How many versions after the chosen one the collapsed section lists."""


def show_query(title: str, query: FilledQuery) -> None:
    """Show query's SQL and, next to it, the values bound to its placeholders."""
    st.subheader(title)
    sql_column, values_column = st.columns([3, 2])
    sql_column.code(query.sql, language="sql")
    if query.parameters:
        values_column.caption("Bound values (sent apart from the SQL)")
        values_column.table(bound_value_rows(query.parameters))
    else:
        values_column.caption("No bound values")


def bound_value_rows(parameters: dict[str, object]) -> list[dict[str, str]]:
    """Return one row per bound value: its placeholder and the value as text."""
    return [
        {"Placeholder": f"%({name})s", "Value": repr(value)}
        for name, value in parameters.items()
    ]


def show_result_rows(schema: str, query: FilledQuery) -> None:
    """Run query as the reader and show its first ANSWER_ROW_LIMIT rows."""
    st.subheader(f"Result (first {ANSWER_ROW_LIMIT} rows)")
    result = run_generated(schema, query, ANSWER_ROW_LIMIT)
    if result is None:
        return
    if not result.rows:
        st.info("The query returned no rows.")
        return
    st.table(records_of(result.columns, result.rows))
    if result.truncated:
        st.caption(f"More rows exist; only the first {ANSWER_ROW_LIMIT} are shown.")


def trail_steps(trail: Trail) -> list[str]:
    """Return the trail as numbered steps: base, each operator, final."""
    return [f"{number}. {line}" for number, line in enumerate(trail.lines(), 1)]


def show_trail(trail: Trail) -> None:
    """Show why this SQL was chosen, one step per line."""
    st.subheader("Why this SQL")
    for step in trail_steps(trail):
        st.text(step)


def version_rows(
    versions: Sequence[ScoredVersion], count: int = OTHER_VERSION_COUNT
) -> list[dict[str, Any]]:
    """Return a row for each of the count versions after the first (the chosen)."""
    return [
        {
            "Rank": rank,
            "Score": f"{scored.score:.3f}",
            "Sentence": scored.sentence,
            "Operators": ", ".join(scored.version.operators) or "none",
        }
        for rank, scored in enumerate(versions[1 : count + 1], start=2)
    ]


def show_other_versions(versions: Sequence[ScoredVersion]) -> None:
    """List the other top versions with their scores, collapsed."""
    rows = version_rows(versions)
    with st.expander(f"Other top versions ({len(rows)})", expanded=False):
        if rows:
            st.table(rows)
        else:
            st.caption("No other version was built.")


def hint_lines(hints: Sequence[ClosestMatch]) -> list[str]:
    """Return each hint as a line, followed by its trail indented."""
    lines = []
    for number, hint in enumerate(hints, start=1):
        lines.append(f"{number}. {hint.sentence} (score {hint.score:.3f})")
        lines += [f"     {line}" for line in hint.trail.lines()]
    return lines


def show_hints(hints: Sequence[ClosestMatch]) -> None:
    """Show the closest versions as hints (sentence, score, trail; no SQL)."""
    st.subheader(f"Closest {len(hints)} matches")
    if not hints:
        st.caption("No version was built to show as a hint.")
        return
    st.text("\n".join(hint_lines(hints)))
