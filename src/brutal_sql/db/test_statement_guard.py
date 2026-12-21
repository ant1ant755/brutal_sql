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
    require_read_only_statement,
)

ACCEPTED = [
    "SELECT 1",
    "  select id FROM t WHERE id = %(value1)s",
    "WITH recent AS (SELECT 1 AS one) SELECT * FROM recent",
    "VALUES (1), (2)",
    "TABLE joins_shop.customer",
    "(SELECT 1) UNION (SELECT 2)",
    '-- a comment\nSELECT "update", "delete" FROM "into"',
    "/* outer /* nested */ COPY */ SELECT 1",
    "SELECT 'delete; copy into' AS words",
    "SELECT E'it\\'s; COPY' AS words",
    'SELECT "a""b;" FROM t',
    'SELECT "orders"."updated_at" FROM "orders"',
]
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
    ("DO $$ BEGIN PERFORM 1; END $$", "never holds"),
    ("DO 'BEGIN PERFORM 1; END'", "not DO"),
    ("SET statement_timeout = 0", "not SET"),
    ("CALL joins_shop.do_something()", "not CALL"),
    ("DELETE FROM joins_shop.complaints", "not DELETE"),
    ("TRUNCATE joins_shop.complaints", "not TRUNCATE"),
    ("SELECT 1; COPY (SELECT 1) TO PROGRAM 'x'", "exactly one statement"),
    ("SELECT 1; SELECT 2", "exactly one statement"),
    ("SELECT 1;", "exactly one statement"),
    ("/* hidden */ COPY (SELECT 1) TO PROGRAM 'x'", "not COPY"),
    ("-- hidden\nDELETE FROM t", "not DELETE"),
    ("/* SELECT */ DO 'BEGIN END'", "not DO"),
    ("   ", "exactly one statement"),
    ("-- only a comment", "exactly one statement"),
    ("SELECT 'unclosed", "unclosed quote"),
    ('SELECT "unclosed', "unclosed quote"),
    ("SELECT $x$ unclosed", "never holds"),
    ("SELECT $$ DELETE; $$ AS words", "never holds"),
    ("SELECT 'costs $5' AS price", "never holds"),
    ("SELECT $1", "never holds"),
    # Review round 2: dollar-quote readings that differ from Postgres.
    (
        "SELECT 1 AS x$a$; COPY (SELECT 1) TO PROGRAM 'touch /tmp/p'; "
        "SELECT 2 AS y$a$",
        "never holds",
    ),
    ("SELECT 1 AS a$$; DELETE FROM t; SELECT 2 AS b$$", "never holds"),
    ("SELECT $é$'$é$; DELETE FROM t; SELECT $é$'$é$", "never holds"),
    (
        "WITH x$a$ AS (DELETE FROM t RETURNING 1), y$a$ AS (SELECT 1) SELECT 1",
        "never holds",
    ),
    ("SELECT 1 AS x$a$ INTO TEMP probe_t FROM (SELECT 1 AS y$a$) s", "never holds"),
    ("SELECT 1 /* unclosed", "unclosed block comment"),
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


def test_literals_and_quoted_names_are_blanked_and_comments_dropped() -> None:
    code = code_without_literals("SELECT 'a;b', \"c;d\" /* e;f */ -- g;h\nFROM t")
    assert ";" not in code
    assert code.split() == ["SELECT", "_", ",", "_", "FROM", "t"]
