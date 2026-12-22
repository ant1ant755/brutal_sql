"""Tests for the statement guard of the read-only runner (ANT-106 review).

Nothing here touches a database: the guard reads the statement text only,
so COPY ... TO PROGRAM is refused without ever being sent.
"""

import pytest

from brutal_sql.db.read_only_errors import (
    ReadOnlyViolationError,
    RefusedStatementError,
)
from brutal_sql.db.statement_guard import (
    code_without_literals,
    refuse_unsafe_text,
    require_read_only_statement,
)

ACCEPTED = [
    "SELECT 1",
    "  select id FROM t WHERE id = %(value1)s",
    "WITH recent AS (SELECT 1 AS one) SELECT * FROM recent",
    "VALUES (1), (2)",
    "TABLE joins_shop.customer",
    "(SELECT 1) UNION (SELECT 2)",
    'SELECT "update", "delete" FROM "into"',
    "SELECT 'delete; copy into' AS words",
    "SELECT 'it''s; COPY' AS words",
    'SELECT "a""b;" FROM t',
    'SELECT "orders"."updated_at" FROM "orders"',
    "SELECT 1\n\tFROM t",
    "SELECT 'he' AS name, 'ue' AS other",
    "SELECT %(value1)s, %(value_2)s, %(_x)s FROM t WHERE a = %(value1)s",
]
NO_COMMENT = "never holds a '--' comment"
NO_BLOCK = "never holds a '/\\*' comment"
NO_DOLLAR = "never holds a '\\$'"
NO_BACKSLASH = "never holds a backslash"
NO_PREFIX = "never holds an E'...' or U& string"
ASCII_ONLY = "only printable ASCII"
PLACEHOLDERS_ONLY = "'%' only in %\\(name\\)s placeholders"
REFUSED = [
    ("COPY (SELECT 1) TO PROGRAM 'touch /tmp/ant106'", "not COPY"),
    ("COPY (SELECT 1) TO '/tmp/ant106.csv'", "not COPY"),
    ("COPY joins_shop.customer TO STDOUT", "not COPY"),
    ("SELECT 1 AS one INTO joins_shop.copied", "may not use INTO"),
    ("WITH gone AS (DELETE FROM t RETURNING id) SELECT * FROM gone", "DELETE"),
    ("WITH added AS (INSERT INTO t VALUES (1) RETURNING id) SELECT 1", "INSERT"),
    ("WITH m AS (UPDATE t SET a = 1 RETURNING a) SELECT * FROM m", "UPDATE"),
    ("WITH m AS (MERGE INTO t USING s ON true DO NOTHING) SELECT 1", "MERGE"),
    ("SELECT * FROM t FOR UPDATE", "UPDATE"),
    ("DO 'BEGIN PERFORM 1; END'", "not DO"),
    ("SET statement_timeout = 0", "not SET"),
    ("CALL joins_shop.do_something()", "not CALL"),
    ("DELETE FROM joins_shop.complaints", "not DELETE"),
    ("TRUNCATE joins_shop.complaints", "not TRUNCATE"),
    ("SELECT 1; COPY (SELECT 1) TO PROGRAM 'x'", "exactly one statement"),
    ("SELECT 1; SELECT 2", "exactly one statement"),
    ("SELECT 1;", "exactly one statement"),
    ("   ", "exactly one statement"),
    ("SELECT 'unclosed", "unclosed quote"),
    ('SELECT "unclosed', "unclosed quote"),
    # Final review: a quote inside a placeholder name; any other "%".
    ("SELECT %(a')s; COPY (SELECT 1) TO PROGRAM 'x'; SELECT %(b')s", PLACEHOLDERS_ONLY),
    (
        "WITH d AS (SELECT %(a')s), e AS (DELETE FROM t RETURNING 1) SELECT %(b')s",
        PLACEHOLDERS_ONLY,
    ),
    ("SELECT %(a')s AS x INTO TEMP probe_t FROM (SELECT %(b')s) s", PLACEHOLDERS_ONLY),
    (
        'WITH d AS (SELECT %(a")s), e AS (DELETE FROM t RETURNING 1) SELECT %(b")s',
        PLACEHOLDERS_ONLY,
    ),
    ("SELECT 5 %% 2", PLACEHOLDERS_ONLY),
    ("SELECT 5 % 2", PLACEHOLDERS_ONLY),
    ("SELECT %(a)d", PLACEHOLDERS_ONLY),
    ("SELECT %s", PLACEHOLDERS_ONLY),
    ("SELECT %(1a)s", PLACEHOLDERS_ONLY),
    ("SELECT %(a b)s", PLACEHOLDERS_ONLY),
    ("SELECT 'a%' AS pattern", PLACEHOLDERS_ONLY),
    # Comments are refused outright, wherever they are.
    ("-- hidden\nDELETE FROM t", NO_COMMENT),
    ("SELECT 1 -- a comment", NO_COMMENT),
    ("SELECT '--' AS dashes", NO_COMMENT),
    ("/* hidden */ COPY (SELECT 1) TO PROGRAM 'x'", NO_BLOCK),
    ("SELECT /* /* nested */ COPY */ 1", NO_BLOCK),
    # Review round 3: a carriage return ends a "--" comment in Postgres.
    ("SELECT 1 --x\r; COPY (SELECT 1) TO PROGRAM 'touch /tmp/p'", NO_COMMENT),
    ("SELECT 1 AS a --x\r INTO TEMP probe_t", NO_COMMENT),
    (
        "WITH a AS (SELECT 1) --x\r, d AS (DELETE FROM t RETURNING 1) SELECT 1",
        NO_COMMENT,
    ),
    ("SELECT 1 AS a\r, 2 AS b", ASCII_ONLY),
    # Review round 3: a non-ASCII letter before E'.
    ("SELECT €E'\\'; COPY (SELECT 1) TO PROGRAM 'touch /tmp/p'; --'", NO_COMMENT),
    ("SELECT €E'\\'; COPY (SELECT 1) TO PROGRAM 'touch /tmp/p'", NO_BACKSLASH),
    ("SELECT éE'x' AS a", ASCII_ONLY),
    ("SELECT €E'x' AS a", ASCII_ONLY),
    # Escape and Unicode strings, backslashes.
    ("SELECT E'it''s' AS a", NO_PREFIX),
    ("SELECT e'x' AS a", NO_PREFIX),
    ("SELECT U&'d\\0061t' AS a", NO_BACKSLASH),
    ("SELECT U&'data' AS a", NO_PREFIX),
    ('SELECT u&"x" FROM t', NO_PREFIX),
    ("SELECT 'a\\' AS a", NO_BACKSLASH),
    # Dollar signs (round 2).
    ("SELECT $x$ unclosed", NO_DOLLAR),
    ("SELECT $$ DELETE; $$ AS words", NO_DOLLAR),
    ("SELECT 'costs $5' AS price", NO_DOLLAR),
    ("SELECT $1", NO_DOLLAR),
    ("SELECT 1 AS x$a$; COPY (SELECT 1) TO PROGRAM 'p'; SELECT 2 AS y$a$", NO_DOLLAR),
    ("SELECT 1 AS a$$; DELETE FROM t; SELECT 2 AS b$$", NO_DOLLAR),
    (
        "WITH x$a$ AS (DELETE FROM t RETURNING 1), y$a$ AS (SELECT 1) SELECT 1",
        NO_DOLLAR,
    ),
    ("SELECT 1 AS x$a$ INTO TEMP probe_t FROM (SELECT 1 AS y$a$) s", NO_DOLLAR),
    ("DO $$ BEGIN PERFORM 1; END $$", NO_DOLLAR),
    # Control characters and non-ASCII text.
    ("SELECT 1\x00", ASCII_ONLY),
    ("SELECT 1\x0b, 2", ASCII_ONLY),
    ("SELECT 1\x0c", ASCII_ONLY),
    ("SELECT 1\x1b", ASCII_ONLY),
    ("SELECT 1\x7f", ASCII_ONLY),
    ("SELECT 'naïve' AS word", ASCII_ONLY),
    ('SELECT "café" FROM t', ASCII_ONLY),
    ("SELECT 1 ", ASCII_ONLY),
    ("ＳＥＬＥＣＴ 1", ASCII_ONLY),
]


@pytest.mark.parametrize("sql", ACCEPTED)
def test_one_plain_read_is_accepted(sql: str) -> None:
    require_read_only_statement(sql)


@pytest.mark.parametrize("sql, message", REFUSED)
def test_anything_else_is_refused_before_it_is_sent(sql: str, message: str) -> None:
    with pytest.raises(RefusedStatementError, match=message) as error:
        require_read_only_statement(sql)
    assert isinstance(error.value, ReadOnlyViolationError)
    assert "/tmp" not in str(error.value), "the statement text was repeated"


@pytest.mark.parametrize("sql", [None, 1, b"SELECT 1"])
def test_sql_that_is_not_text_is_refused(sql: object) -> None:
    with pytest.raises(RefusedStatementError, match="sql must be a string"):
        require_read_only_statement(sql)
    with pytest.raises(RefusedStatementError, match="sql must be a string"):
        code_without_literals(sql)


def test_plain_ascii_with_newlines_and_tabs_passes_the_text_check() -> None:
    refuse_unsafe_text("SELECT\n\t'x' AS \"a\" FROM t WHERE id = %(value1)s")


def test_literals_and_quoted_names_are_blanked() -> None:
    code = code_without_literals("SELECT 'a;b', \"c;d\", 'it''s' FROM t")
    assert ";" not in code
    assert code.split() == ["SELECT", "_", ",", "_", ",", "_", "FROM", "t"]
