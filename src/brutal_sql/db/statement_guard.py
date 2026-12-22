"""Refuse any statement that is not one plain read, before it is sent (M5.15).

A read-only transaction stops INSERT, UPDATE and DELETE, but not COPY ... TO
PROGRAM or COPY ... TO '<file>', which run as the server's user. So the
runner first reads the statement itself. It does not try to follow
Postgres's lexer (comments, escape strings and dollar quotes each read
differently from any simple scanner); it refuses everything that would need
one, first, then checks what is left:

0. A "%" anywhere except as part of exactly %(identifier)s (identifier
   [A-Za-z_][A-Za-z0-9_]*). psycopg reads the whole %(...)s as one
   placeholder, so a quote inside one (%(a')s) would read differently
   here; this check runs before anything else, literals included.
1. Refused characters, anywhere: "--" and "/*" (comments), "$" (dollar
   quotes, $n parameters), a backslash, an E'...' or U&... prefix (escape
   and Unicode strings), any non-ASCII character, and any control
   character except newline and tab (a carriage return ends a "--"
   comment in Postgres).
2. Exactly one statement: no ";" outside plain '...' strings (quotes
   doubled) and "..." names.
3. The first keyword, after whitespace and opening brackets, is SELECT,
   WITH, VALUES or TABLE.
4. None of the words INSERT, UPDATE, DELETE, MERGE, INTO, COPY or TRUNCATE
   outside strings and quoted names. This refuses a data-modifying CTE,
   SELECT ... INTO and SELECT ... FOR UPDATE.

Generated SQL is plain ASCII, quotes every identifier and binds every value
as a %(name)s parameter, so it never needs anything refused here. Messages
name the rule or keyword, never the statement or a value.
"""

import re

from brutal_sql.db.read_only_errors import RefusedStatementError

ALLOWED_FIRST_KEYWORDS = frozenset({"SELECT", "WITH", "VALUES", "TABLE"})
FORBIDDEN_KEYWORDS = frozenset(
    {"INSERT", "UPDATE", "DELETE", "MERGE", "INTO", "COPY", "TRUNCATE"}
)
_OPENER = re.compile(r"['\"]")
_PLAIN_STRING = re.compile(r"'(?:[^']|'')*'")
_QUOTED_IDENTIFIER = re.compile(r'"(?:[^"]|"")*"')
_REFUSED_TEXT = (
    ("--", "a '--' comment"),
    ("/*", "a '/*' comment"),
    ("$", "a '$'"),
    ("\\", "a backslash"),
)
PLACEHOLDER_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
"""What a %(name)s placeholder name, and so a parameter key, must match."""
_PLACEHOLDER = re.compile(r"%\([A-Za-z_][A-Za-z0-9_]*\)s")
_STRING_PREFIX = re.compile(r"(?<![A-Za-z0-9_])(?:[eE]'|[uU]&)")
_CONTROL_OR_NON_ASCII = re.compile(r"[^\x20-\x7e\n\t]")
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FIRST_WORD = re.compile(r"[\s(]*([A-Za-z_]+)")


def require_read_only_statement(sql: str) -> None:
    """Raise RefusedStatementError unless sql is one plain read statement.

    See the module docstring for what is accepted.
    """
    refuse_unsafe_text(sql)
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


def refuse_unsafe_text(sql: object) -> None:
    """Raise RefusedStatementError if sql holds anything rule 1 refuses.

    Raises it too if sql is not a string.
    """
    if not isinstance(sql, str):
        raise RefusedStatementError("sql must be a string")
    if "%" in _PLACEHOLDER.sub("", sql):
        raise RefusedStatementError(
            "a generated statement holds '%' only in %(name)s placeholders"
        )
    for text, what in _REFUSED_TEXT:
        if text in sql:
            raise RefusedStatementError(f"a generated statement never holds {what}")
    if _CONTROL_OR_NON_ASCII.search(sql):
        raise RefusedStatementError(
            "a generated statement holds only printable ASCII, newlines and tabs"
        )
    if _STRING_PREFIX.search(sql):
        raise RefusedStatementError(
            "a generated statement never holds an E'...' or U& string"
        )


def code_without_literals(sql: str) -> str:
    """Return sql with plain '...' strings and "..." names replaced by "_".

    sql must have passed refuse_unsafe_text: no comments, escape strings or
    dollar quotes are read here. Raises RefusedStatementError if sql is not
    text, or a string or quoted name is never closed.
    """
    if not isinstance(sql, str):
        raise RefusedStatementError("sql must be a string")
    parts, position = [], 0
    while (opener := _OPENER.search(sql, position)) is not None:
        pattern = _PLAIN_STRING if opener.group() == "'" else _QUOTED_IDENTIFIER
        closed = pattern.match(sql, opener.start())
        if closed is None:
            raise RefusedStatementError("the statement has an unclosed quote")
        parts += [sql[position : opener.start()], " _ "]
        position = closed.end()
    parts.append(sql[position:])
    return "".join(parts)
