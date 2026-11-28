"""Tests for the smoke and full benchmark subsets."""

import json
from collections import Counter
from pathlib import Path

import pytest

from brutal_sql.benchmark.format import (
    BenchmarkFormatError,
    BenchmarkRecord,
    record_to_dict,
)
from brutal_sql.benchmark.subsets import (
    Subset,
    check_subset,
    choose_smoke,
    describe,
    full_ids,
    load_sources,
    load_subset,
    main,
    select_by_ids,
    write_subset,
)


def make_record(
    index: int, schema: str, patterns: tuple[int, ...], review: str | None = None
) -> BenchmarkRecord:
    """A minimal spider-style record."""
    return BenchmarkRecord(
        id=f"spider/dev/{index:04d}",
        source="spider",
        licence="CC BY-SA 4.0",
        schema=schema,
        question="q?",
        expected_sql="SELECT 1",
        ordered=False,
        patterns=patterns,
        needs_review=review,
    )


def make_records() -> list[BenchmarkRecord]:
    """300 records over 20 schemas: pattern 1 is common, patterns 2-15 rarer.

    Pattern 16 has one record only; pattern 13 has none.
    """
    records = []
    for index in range(300):
        pattern = 1 if index % 3 else 2 + (index // 3) % 14
        patterns = (pattern,) if pattern != 13 else (14,)
        records.append(make_record(index, f"spider_db{index % 20}", patterns))
    records.append(make_record(300, "spider_rare", (16,)))
    records.append(make_record(301, "spider_db0", (1,), review="different order"))
    return records


def by_id(records: list[BenchmarkRecord]) -> dict[str, BenchmarkRecord]:
    """Map id -> record."""
    return {record.id: record for record in records}


def test_smoke_has_the_stated_size() -> None:
    assert len(choose_smoke(make_records())) == 50


def test_smoke_has_two_per_pattern_where_available() -> None:
    records = make_records()
    chosen = [by_id(records)[i] for i in choose_smoke(records)]
    counts = Counter(p for record in chosen for p in record.patterns)
    for pattern in range(1, 16):
        if pattern != 13:
            assert counts[pattern] >= 2, f"pattern {pattern}"
    assert counts[16] == 1
    assert counts[13] == 0


def test_smoke_covers_at_least_ten_schemas() -> None:
    records = make_records()
    chosen = [by_id(records)[i] for i in choose_smoke(records)]
    assert len({record.schema for record in chosen}) >= 10


def test_smoke_skips_records_needing_review() -> None:
    assert "spider/dev/0301" not in choose_smoke(make_records(), size=302)


def test_same_seed_gives_same_ids_and_other_seed_differs() -> None:
    records = make_records()
    assert choose_smoke(records, seed=7) == choose_smoke(
        list(reversed(records)), seed=7
    )
    assert choose_smoke(records, seed=7) != choose_smoke(records, seed=8)


def test_smoke_of_few_records_takes_them_all() -> None:
    records = [make_record(i, "spider_a", (1,)) for i in range(5)]
    assert choose_smoke(records) == [r.id for r in records]


def test_smoke_of_no_records_is_empty() -> None:
    assert choose_smoke([]) == []


def test_full_has_every_id() -> None:
    records = make_records()
    assert full_ids(records) == sorted(r.id for r in records)


def test_every_subset_id_exists() -> None:
    records = make_records()
    for name, ids in (("smoke", choose_smoke(records)), ("full", full_ids(records))):
        check_subset(Subset(name, 1, ("x",), tuple(ids)), records)


def test_unknown_subset_id_is_rejected() -> None:
    subset = Subset("smoke", 1, ("x",), ("spider/dev/0000", "spider/dev/9999"))
    with pytest.raises(BenchmarkFormatError, match="1 unknown ids.*9999"):
        check_subset(subset, make_records())


def test_select_by_ids_keeps_subset_order() -> None:
    records = make_records()
    chosen = select_by_ids(records, ["spider/dev/0005", "spider/dev/0001"])
    assert [r.id for r in chosen] == ["spider/dev/0005", "spider/dev/0001"]


def test_subset_file_round_trips(tmp_path: Path) -> None:
    subset = Subset("smoke", 3, ("a.jsonl",), ("spider/dev/0001",))
    write_subset(subset, tmp_path / "s" / "smoke.json")
    assert load_subset(tmp_path / "s" / "smoke.json") == subset


@pytest.mark.parametrize("text", ["not json", '{"name": "smoke"}', "[1, 2]"])
def test_malformed_subset_file_is_rejected(tmp_path: Path, text: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(text)
    with pytest.raises(BenchmarkFormatError, match="bad.json is not a subset file"):
        load_subset(path)


def write_records(path: Path, records: list[BenchmarkRecord]) -> Path:
    """Write records as JSON Lines."""
    path.write_text("".join(json.dumps(record_to_dict(r)) + "\n" for r in records))
    return path


def test_load_sources_rejects_an_id_in_two_files(tmp_path: Path) -> None:
    record = make_record(1, "spider_a", (1,))
    first = write_records(tmp_path / "a.jsonl", [record])
    second = write_records(tmp_path / "b.jsonl", [record])
    with pytest.raises(BenchmarkFormatError, match="in both a.jsonl and b.jsonl"):
        load_sources([first, second])


def test_load_sources_missing_file_fails(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_sources([tmp_path / "absent.jsonl"])


def test_describe_counts_records_schemas_and_patterns() -> None:
    records = [make_record(1, "a", (1, 2)), make_record(2, "b", (2,))]
    subset = Subset("full", None, (), ("spider/dev/0001", "spider/dev/0002"))
    assert describe(subset, records) == "full: 2 records, 2 schemas; 1:1, 2:2"


def test_main_writes_smoke_and_full(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write_records(tmp_path / "bench.jsonl", make_records())
    out = tmp_path / "subsets"
    main(["--benchmark", str(source), "--seed", "5", "--out", str(out)])
    smoke, full = load_subset(out / "smoke.json"), load_subset(out / "full.json")
    assert (len(smoke.ids), smoke.seed, smoke.sources) == (50, 5, ("bench.jsonl",))
    assert len(full.ids) == 302
    assert "smoke: 50 records" in capsys.readouterr().out
