"""Tests for the optional needs_review field of benchmark records."""

import pytest

from brutal_sql.benchmark.format import (
    BenchmarkFormatError,
    record_from_dict,
    record_to_dict,
)

BASE = {
    "id": "spider/dev/0001",
    "source": "spider",
    "licence": "CC BY-SA 4.0",
    "schema": "spider_concert_singer",
    "question": "How many singers?",
    "expected_sql": "SELECT count(*) FROM singer",
    "ordered": False,
    "patterns": [],
}


def test_needs_review_defaults_to_none() -> None:
    assert record_from_dict(BASE).needs_review is None


def test_needs_review_text_round_trips() -> None:
    record = record_from_dict(BASE | {"needs_review": "same rows, different order"})
    assert record.needs_review == "same rows, different order"
    assert record_from_dict(record_to_dict(record)) == record


@pytest.mark.parametrize("value", ["", "  ", 3, True])
def test_needs_review_must_be_text(value: object) -> None:
    with pytest.raises(BenchmarkFormatError, match="needs_review"):
        record_from_dict(BASE | {"needs_review": value})
