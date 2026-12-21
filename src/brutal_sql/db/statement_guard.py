"""Refuse any statement that is not one plain read, before it is sent (M5.15).

A read-only transaction stops INSERT, UPDATE and DELETE, but not COPY ... TO
PROGRAM or COPY ... TO '<file>', which run as the server's user. So the
runner first reads the statement itself and accepts only:

* no "$" anywhere: generated SQL never has one (values are %(name)s
  parameters), and Postgres's dollar quotes and "$" inside identifiers
  (x$a$) read differently from any simple scanner, so they are refused
  rather than parsed;
* exactly one statement, with no ";" outside quotes and comments;
* whose first keyword, after whitespace, comments and opening brackets, is
  SELECT, WITH, VALUES or TABLE;
* with none of the words INSERT, UPDATE, DELETE, MERGE, INTO, COPY or
  TRUNCATE outside string literals, quoted identifiers and comments. This
  refuses a data-modifying CTE (WITH gone AS (DELETE ...)), SELECT ... INTO
  and SELECT ... FOR UPDATE.

String literals are read with standard_conforming_strings on (the Postgres
default, which a guarded statement cannot change): a backslash escapes only
inside E'...'.

Generated SQL quotes every identifier and binds every value, so a column
named "update" or a value 'delete' never trips the check. Messages name the
keyword found, never the statement or a value.
"""

import re

from brutal_sql.db.read_only_errors import RefusedStatementError

ALLOWED_FIRST_KEYWORDS = frozenset({"SELECT", "WITH", "VALUES", "TABLE"})
FORBIDDEN_KEYWORDS = frozenset(
    {"INSERT", "UPDATE", "DELETE", "MERGE", "INTO", "COPY", "TRUNCATE"}
)
_OPENER = re.compile(r"--|/\*|(?<![\w$])[eE]'|'|\"")
_ESCAPE_STRING = re.compile(r"[eE]'(?:[^'\\]|''|\\.)*'", re.DOTALL)
_PLAIN_STRING = re.compile(r"'(?:[^']|'')*'")
_QUOTED_IDENTIFIER = re.compile(r'"(?:[^"]|"")*"')
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FIRST_WORD = re.compile(r"[\s(]*([A-Za-z_]+)")


def require_read_only_statement(sql: str) -> None:
    """Raise RefusedStatementError unless sql is one plain read statement.

    See the module docstring for what is accepted.
    """
    _refuse_dollar(sql)
    code = code_without_literals(sql)
    if ";" in code or not code.strip():
        raise RefusedStatementError(
            "exactly one statement may run, with no ';' outside quotes"
        )
    first = _FIRST_WORD.match(code)
    keyword = first.group(1).upper() if first else ""
    if keyword not in ALLOWED_FIRST_KEYWORDS:
        raise RefusedStatementError(
            f"only SELECT, WITH, VALUES or TABLE statements run here, "
            f"not {keyword or 'this statement'}"
        )
    found = sorted({word.upper() for word in _WORD.findall(code)} & FORBIDDEN_KEYWORDS)
    if found:
        raise RefusedStatementError(
            f"a read-only statement may not use {', '.join(found)}"
        )


def _refuse_dollar(sql: object) -> None:
    """Raise RefusedStatementError if sql is text holding a "$"."""
    if isinstance(sql, str) and "$" in sql:
        raise RefusedStatementError(
            "a generated statement never holds '$' (dollar quotes and $n "
            "parameters are refused)"
        )


def code_without_literals(sql: str) -> str:
    """Return sql with comments blanked and literals and quoted names as "_".

    sql must hold no "$" (require_read_only_statement refuses it first).
    Raises RefusedStatementError if sql is not text, or a string, quoted
    name or block comment is never closed.
    """
    if not isinstance(sql, str):
        raise RefusedStatementError("sql must be a string")
    parts, position = [], 0
    while (opener := _OPENER.search(sql, position)) is not None:
        parts.append(sql[position : opener.start()])
        end = _literal_end(sql, opener)
        parts.append(" " if opener.group().startswith(("--", "/*")) else " _ ")
        position = end
    parts.append(sql[position:])
    return "".join(parts)


def _literal_end(sql: str, opener: re.Match[str]) -> int:
    """Return where the comment, literal or quoted name opened by opener ends."""
    text, start = opener.group(), opener.start()
    if text == "--":
        newline = sql.find("\n", start)
        return len(sql) if newline < 0 else newline
    if text == "/*":
        return _block_comment_end(sql, start)
    pattern = {"'": _PLAIN_STRING, '"': _QUOTED_IDENTIFIER}.get(text, _ESCAPE_STRING)
    closed = pattern.match(sql, start)
    return _require_closed(closed.end() if closed else -1, "quote")


def _block_comment_end(sql: str, start: int) -> int:
    """Return the end of the (possibly nested) block comment at start."""
    depth, position = 0, start
    while position < len(sql):
        pair = sql[position : position + 2]
        if pair in ("/*", "*/"):
            depth += 1 if pair == "/*" else -1
            position += 2
            if depth == 0:
                return position
        else:
            position += 1
    return _require_closed(-1, "block comment")


def _require_closed(position: int, what: str) -> int:
    if position < 0:
        raise RefusedStatementError(f"the statement has an unclosed {what}")
    return position
