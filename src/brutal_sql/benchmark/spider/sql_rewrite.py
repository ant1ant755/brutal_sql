"""Rewrite Spider's SQLite SQL so it runs on the Postgres schemas from B.03.

Rewrite rules, applied outside single-quoted strings:

1. Double-quoted string literals become single-quoted: ``"France"`` ->
   ``'France'`` (embedded ``'`` doubled, ``""`` undoubled). SQLite reads a
   double-quoted word as a string when no column has that name; in Spider's
   SQL they are always strings.
2. ``LIKE`` becomes ``ILIKE``: SQLite's LIKE ignores case for ASCII letters.

Needing no rewrite:

- Identifier case: B.03 lowercased every table and column name, and Postgres
  folds unquoted names to lower case.
- Table names stay unqualified: run the SQL with ``search_path`` set to the
  record's schema.
- Spider's dev SQL has no backticks, date functions, ``LIMIT a, b`` or ``||``.

Not rewritten (such questions are rejected with Postgres's error): SQLite's
loose GROUP BY (selecting a column that is neither grouped nor aggregated) and
comparisons between a text column and a number, since fixing either changes
what the query means or needs real type inference.
"""

import re

LIKE_PATTERN = re.compile(r"\bLIKE\b", re.IGNORECASE)
ORDER_BY_PATTERN = re.compile(r"\bORDER\s+BY\b", re.IGNORECASE)
LIMIT_PATTERN = re.compile(r"\bLIMIT\b", re.IGNORECASE)
REWRITE_RULES = (
    "double-quoted string literals become single-quoted",
    "LIKE becomes ILIKE",
)


class SqlRewriteError(ValueError):
    """Raised when SQL can't be rewritten, e.g. it has an unclosed quote."""


def _closing_quote(sql: str, opening: int) -> int:
    """Return the index of the quote closing the one at opening ("" escapes)."""
    quote, index = sql[opening], opening + 1
    while index < len(sql):
        if sql[index] == quote:
            if sql[index + 1 : index + 2] == quote:
                index += 2
                continue
            return index
        index += 1
    raise SqlRewriteError(f"unclosed {quote} quote at position {opening}: {sql}")


def split_quoted(sql: str) -> list[tuple[str, str]]:
    """Split sql into ("code" | "single" | "double", text) parts.

    Quoted parts hold the text between the quotes, still escaped.
    """
    parts, start, index = [], 0, 0
    while index < len(sql):
        if sql[index] not in "'\"":
            index += 1
            continue
        if start < index:
            parts.append(("code", sql[start:index]))
        end = _closing_quote(sql, index)
        kind = "single" if sql[index] == "'" else "double"
        parts.append((kind, sql[index + 1 : end]))
        index = start = end + 1
    if start < len(sql):
        parts.append(("code", sql[start:]))
    return parts


def _rewrite_part(kind: str, text: str) -> str:
    """Apply the rewrite rules to one part of the SQL."""
    if kind == "code":
        return LIKE_PATTERN.sub("ILIKE", text)
    if kind == "double":
        text = text.replace('""', '"').replace("'", "''")
    return f"'{text}'"


def rewrite_for_postgres(sql: str) -> str:
    """Return Spider SQL rewritten for Postgres (see the module docstring)."""
    return "".join(_rewrite_part(kind, text) for kind, text in split_quoted(sql))


def _has_top_level(sql: str, pattern: re.Pattern[str]) -> bool:
    """True when pattern occurs outside any parentheses and outside strings."""
    code = "".join(text if kind == "code" else "''" for kind, text in split_quoted(sql))
    for match in pattern.finditer(code):
        before = code[: match.start()]
        if before.count("(") == before.count(")"):
            return True
    return False


def has_top_level_order_by(sql: str) -> bool:
    """True when sql has ORDER BY outside any subquery and outside strings."""
    return _has_top_level(sql, ORDER_BY_PATTERN)


def has_top_level_limit(sql: str) -> bool:
    """True when sql has LIMIT outside any subquery and outside strings."""
    return _has_top_level(sql, LIMIT_PATTERN)
