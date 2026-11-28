"""Tests for tagging benchmark records with derived-table patterns 1-16."""

import json
from pathlib import Path

import pytest

from brutal_sql.benchmark.format import BenchmarkRecord, record_to_dict
from brutal_sql.benchmark.loader import load_benchmark
from brutal_sql.benchmark.spider.fetch import REPOSITORY_ROOT
from brutal_sql.benchmark.spider.sql_rewrite import rewrite_for_postgres
from brutal_sql.benchmark.tag_patterns import (
    PatternDetectionError,
    count_by_pattern,
    detect_patterns,
    format_counts,
    main,
    tag_records,
)

# One hand-written example per pattern, over a small shop schema:
# customer(id, zip), orders(id, customer_id, amount, ordered_on),
# complaints(id, customer_id), product(id, category), item(order_id, product_id),
# employee(id, manager_id).
EXAMPLES = {
    1: "SELECT c.zip, o.amount FROM customer c JOIN orders o ON o.customer_id = c.id",
    2: "SELECT c.id FROM customer c WHERE NOT EXISTS (SELECT 1 FROM orders o "
    "JOIN item i ON i.order_id = o.id WHERE o.customer_id = c.id)",
    3: "SELECT c.id FROM customer c WHERE c.id IN (SELECT customer_id FROM orders)",
    4: "SELECT c.id, c.zip, z.n FROM (SELECT customer_id, count(*) AS n FROM orders "
    "GROUP BY customer_id) z JOIN customer c ON c.id = z.customer_id",
    5: "SELECT c.id, o.n, p.m FROM customer c "
    "JOIN (SELECT customer_id, count(*) AS n FROM orders GROUP BY customer_id) o "
    "ON o.customer_id = c.id "
    "JOIN (SELECT customer_id, count(*) AS m FROM complaints GROUP BY customer_id) p "
    "ON p.customer_id = c.id",
    6: "SELECT c.zip, avg(z.n) FROM customer c JOIN (SELECT customer_id, count(*) "
    "AS n FROM orders GROUP BY customer_id) z ON z.customer_id = c.id GROUP BY c.zip",
    7: "SELECT customer_id FROM orders GROUP BY customer_id HAVING count(*) > 3",
    8: "SELECT c.id, count(o.id) FROM customer c LEFT JOIN orders o "
    "ON o.customer_id = c.id GROUP BY c.id",
    9: "SELECT id FROM orders WHERE amount > (SELECT avg(amount) FROM orders)",
    10: "SELECT o.id FROM orders o WHERE o.amount > (SELECT avg(x.amount) "
    "FROM orders x WHERE x.customer_id = o.customer_id)",
    11: "SELECT * FROM (SELECT o.*, row_number() OVER (PARTITION BY customer_id "
    "ORDER BY ordered_on DESC) AS rn FROM orders o) ranked WHERE rn <= 1",
    12: "SELECT customer_id FROM orders GROUP BY customer_id "
    "ORDER BY count(*) DESC LIMIT 1",
    13: "SELECT 100.0 * count(DISTINCT p.id) / count(DISTINCT o.id) FROM orders o "
    "JOIN complaints p ON p.customer_id = o.customer_id",
    14: "SELECT customer_id FROM orders UNION SELECT customer_id FROM complaints",
    15: "SELECT id, ordered_on - lag(ordered_on) OVER (PARTITION BY customer_id "
    "ORDER BY ordered_on) FROM orders",
    16: "WITH RECURSIVE under AS (SELECT id FROM employee WHERE manager_id = 2 "
    "UNION ALL SELECT e.id FROM employee e JOIN under u ON e.manager_id = u.id) "
    "SELECT id FROM under",
}


@pytest.mark.parametrize("pattern", sorted(EXAMPLES))
def test_each_example_is_tagged_with_its_pattern(pattern: int) -> None:
    assert pattern in detect_patterns(EXAMPLES[pattern])


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        (EXAMPLES[1], (1,)),
        (EXAMPLES[2], (2,)),
        (EXAMPLES[16], (16,)),
        ("SELECT id FROM orders WHERE amount > 10", (1,)),
        (
            "SELECT o.id FROM orders o LEFT JOIN item i ON i.order_id = o.id "
            "WHERE i.order_id IS NULL",
            (2,),
        ),
        ("SELECT id FROM customer EXCEPT SELECT customer_id FROM orders", (2,)),
        ("SELECT id FROM customer INTERSECT SELECT customer_id FROM orders", (3,)),
        ("SELECT a, sum(b) OVER (PARTITION BY a ORDER BY c) FROM t", (15,)),
        ("SELECT a, avg(b) OVER (PARTITION BY a) FROM t", (10,)),
    ],
)
def test_exact_patterns(sql: str, expected: tuple[int, ...]) -> None:
    assert detect_patterns(sql) == expected


def test_keywords_inside_strings_are_not_features() -> None:
    sql = "SELECT id FROM t WHERE note = 'NOT IN (SELECT 1) UNION LIMIT 1'"
    assert detect_patterns(sql) == (1,)


def test_uncorrelated_subquery_is_not_per_group() -> None:
    assert 10 not in detect_patterns(EXAMPLES[9])


def test_order_by_without_limit_is_not_best_overall() -> None:
    assert detect_patterns("SELECT id FROM orders ORDER BY amount") == (1,)


def test_ranking_window_is_not_previous_row() -> None:
    assert 15 not in detect_patterns(EXAMPLES[11])


def test_union_inside_recursive_cte_is_not_a_set_operation() -> None:
    assert 14 not in detect_patterns(EXAMPLES[16])


def test_unparseable_sql_raises() -> None:
    with pytest.raises(PatternDetectionError, match="cannot parse SQL"):
        detect_patterns("SELECT FROM WHERE (")


def test_subquery_matching_no_rule_raises() -> None:
    with pytest.raises(PatternDetectionError, match="no pattern matches"):
        detect_patterns("SELECT (SELECT max(id) FROM orders) AS top")


def make_record(record_id: str, sql: str) -> BenchmarkRecord:
    """A record with no patterns yet."""
    return BenchmarkRecord(
        record_id, "handmade", "MIT", "s", "q?", sql, False, patterns=()
    )


def test_tag_records_sets_patterns() -> None:
    tagged = tag_records(
        [make_record("a", EXAMPLES[7]), make_record("b", EXAMPLES[14])]
    )
    assert [record.patterns for record in tagged] == [(7,), (14,)]


def test_tag_records_names_the_failing_record() -> None:
    with pytest.raises(PatternDetectionError, match="^bad: cannot parse"):
        tag_records([make_record("bad", "SELECT FROM (")])


def test_count_by_pattern_lists_all_sixteen() -> None:
    counts = count_by_pattern(tag_records([make_record("a", EXAMPLES[2])]))
    assert len(counts) == 16
    assert counts[2] == 1 and sum(counts.values()) == 1


def test_format_counts() -> None:
    assert format_counts({1: 3, 2: 0}) == "pattern  1: 3\npattern  2: 0"


def test_main_tags_files_in_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "bench.jsonl"
    record = record_to_dict(make_record("a", EXAMPLES[12]))
    path.write_text(json.dumps(record) + "\n")
    main([str(path)])
    assert load_benchmark(path)[0].patterns == (12,)
    assert "pattern 12: 1" in capsys.readouterr().out


def test_main_with_missing_file_fails(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        main([str(tmp_path / "absent.jsonl")])


def test_every_spider_dev_query_gets_a_pattern() -> None:
    dev = REPOSITORY_ROOT / "data" / "spider" / "spider_data" / "dev.json"
    if not dev.is_file():
        pytest.fail(
            f"{dev} not found; run `python -m brutal_sql.benchmark.spider.fetch`",
            pytrace=False,
        )
    questions = json.loads(dev.read_text("utf-8"))
    for index, question in enumerate(questions):
        patterns = detect_patterns(rewrite_for_postgres(question["query"]))
        assert patterns, f"dev question {index} has no pattern"
