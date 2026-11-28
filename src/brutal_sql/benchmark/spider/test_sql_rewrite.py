"""Unit tests for rewriting Spider SQLite SQL for Postgres."""

import pytest

from brutal_sql.benchmark.spider.sql_rewrite import (
    SqlRewriteError,
    has_top_level_limit,
    has_top_level_order_by,
    rewrite_for_postgres,
    split_quoted,
)


def test_double_quoted_strings_become_single_quoted() -> None:
    sql = 'SELECT name FROM country WHERE continent = "Europe"'
    assert rewrite_for_postgres(sql) == (
        "SELECT name FROM country WHERE continent = 'Europe'"
    )


def test_apostrophe_inside_double_quotes_is_doubled() -> None:
    sql = 'SELECT 1 FROM t WHERE name = "O\'Neil"'
    assert rewrite_for_postgres(sql) == "SELECT 1 FROM t WHERE name = 'O''Neil'"


def test_doubled_double_quote_inside_string_is_undoubled() -> None:
    assert rewrite_for_postgres('SELECT "say ""hi"""') == "SELECT 'say \"hi\"'"


def test_single_quoted_strings_are_kept() -> None:
    sql = "SELECT 1 FROM t WHERE a = 'it''s' AND b = 'x'"
    assert rewrite_for_postgres(sql) == sql


def test_like_becomes_ilike_but_not_inside_strings() -> None:
    sql = "SELECT title FROM book WHERE title like '%LIKE%' AND x NOT LIKE \"a%\""
    assert rewrite_for_postgres(sql) == (
        "SELECT title FROM book WHERE title ILIKE '%LIKE%' AND x NOT ILIKE 'a%'"
    )


def test_words_containing_like_are_kept() -> None:
    sql = "SELECT likes, unlike_count FROM t"
    assert rewrite_for_postgres(sql) == sql


def test_unclosed_quote_raises() -> None:
    with pytest.raises(SqlRewriteError, match="unclosed ' quote at position"):
        rewrite_for_postgres("SELECT 'oops FROM t")
    with pytest.raises(SqlRewriteError, match='unclosed " quote'):
        split_quoted('SELECT "oops')


def test_split_quoted_parts() -> None:
    assert split_quoted("a = 'x' OR b = \"y\"") == [
        ("code", "a = "),
        ("single", "x"),
        ("code", " OR b = "),
        ("double", "y"),
    ]


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT a FROM t ORDER BY a", True),
        ("SELECT a FROM t order  by a DESC LIMIT 1", True),
        ("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 3)", False),
        ("SELECT a FROM t WHERE b = 'ORDER BY'", False),
        ("SELECT a FROM t", False),
    ],
)
def test_has_top_level_order_by(sql: str, expected: bool) -> None:
    assert has_top_level_order_by(sql) is expected


def test_has_top_level_limit() -> None:
    assert has_top_level_limit("SELECT a FROM t ORDER BY a LIMIT 1")
    assert not has_top_level_limit("SELECT a FROM t WHERE a IN (SELECT a LIMIT 1)")
