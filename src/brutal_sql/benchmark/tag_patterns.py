"""Tag benchmark records with the derived-table patterns (1-16) their SQL uses.

Usage (rewrites each file's patterns in place and prints a count per pattern)::

    poetry run python -m brutal_sql.benchmark.tag_patterns FILE.jsonl [FILE ...]

The detection rules are in pattern_detectors. A query with no detected feature
gets pattern 1 when it is a plain join or single-table query; SQL that does not
parse, or that has a subquery but matches no rule, raises PatternDetectionError.
"""

import argparse
import dataclasses
import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import sqlglot
from sqlglot.errors import ParseError

from brutal_sql.benchmark.format import (
    BenchmarkFormatError,
    BenchmarkRecord,
    record_to_dict,
)
from brutal_sql.benchmark.loader import load_benchmark
from brutal_sql.benchmark.pattern_detectors import DETECTORS, plain_joins_only


class PatternDetectionError(BenchmarkFormatError):
    """Raised when a query's patterns can't be detected."""


def detect_patterns(sql: str) -> tuple[int, ...]:
    """Return the sorted pattern numbers sql uses (at least one)."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except ParseError as error:
        raise PatternDetectionError(f"cannot parse SQL: {error}") from error
    found = tuple(number for number, detects in DETECTORS if detects(tree))
    if found:
        return found
    if plain_joins_only(tree):
        return (1,)
    raise PatternDetectionError(f"no pattern matches this query: {sql}")


def tag_records(records: Iterable[BenchmarkRecord]) -> list[BenchmarkRecord]:
    """Return copies of records with patterns detected from expected_sql.

    An error names the record id.
    """
    tagged = []
    for record in records:
        try:
            patterns = detect_patterns(record.expected_sql)
        except PatternDetectionError as error:
            raise PatternDetectionError(f"{record.id}: {error}") from error
        tagged.append(dataclasses.replace(record, patterns=patterns))
    return tagged


def count_by_pattern(records: Iterable[BenchmarkRecord]) -> dict[int, int]:
    """Return pattern number -> number of records using it, for all 16."""
    counts = Counter(number for record in records for number in record.patterns)
    return {number: counts.get(number, 0) for number in range(1, 17)}


def tag_benchmark_file(path: Path) -> list[BenchmarkRecord]:
    """Tag every record in a JSONL file, rewrite the file, return the records."""
    records = tag_records(load_benchmark(path))
    lines = [json.dumps(record_to_dict(record)) for record in records]
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return records


def format_counts(counts: dict[int, int]) -> str:
    """Return one 'pattern N: count' line per pattern."""
    return "\n".join(f"pattern {number:2d}: {n}" for number, n in counts.items())


def main(arguments: list[str] | None = None) -> None:
    """Tag the given benchmark files in place and print counts per pattern."""
    parser = argparse.ArgumentParser(description="Tag benchmark patterns.")
    parser.add_argument("files", nargs="+", type=Path)
    records = []
    for path in parser.parse_args(arguments).files:
        records.extend(tag_benchmark_file(path))
    print(f"records: {len(records)}")
    print(format_counts(count_by_pattern(records)))


if __name__ == "__main__":
    main()
