"""Benchmark subsets: a small `smoke` set for every ticket, `full` for milestones.

A subset is a list of record ids, not a copy of the records::

    poetry run python -m brutal_sql.benchmark.subsets [--benchmark FILE ...]

writes data/benchmark/subsets/smoke.json and full.json (gitignored, since the
ids come from locally generated Spider records). Reports take a `--subset FILE`
option: they call load_subset(path), check_subset(subset, records) and
select_by_ids(records, subset.ids).
"""

import argparse
import json
import random
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from brutal_sql.benchmark.format import BenchmarkFormatError, BenchmarkRecord
from brutal_sql.benchmark.loader import load_benchmark
from brutal_sql.benchmark.spider.fetch import REPOSITORY_ROOT

BENCHMARK_DIRECTORY = REPOSITORY_ROOT / "data" / "benchmark"
SUBSET_DIRECTORY = BENCHMARK_DIRECTORY / "subsets"
REQUIRED_SOURCES = (
    BENCHMARK_DIRECTORY / "spider_dev.jsonl",
    REPOSITORY_ROOT
    / "src"
    / "brutal_sql"
    / "benchmark"
    / "handmade"
    / "handmade.jsonl",
)
MERGED_SOURCE_GLOB = "merged_*.jsonl"
SMOKE_SEED = 20261128
SMOKE_SIZE = 50
PER_PATTERN = 2
MIN_SCHEMAS = 10


@dataclass(frozen=True)
class Subset:
    """A named list of record ids, with the seed and source files it came from."""

    name: str
    seed: int | None
    sources: tuple[str, ...]
    ids: tuple[str, ...]


def default_sources() -> list[Path]:
    """Return the Spider and hand-made files plus any merged-schema files."""
    merged = sorted(BENCHMARK_DIRECTORY.glob(MERGED_SOURCE_GLOB))
    return [*REQUIRED_SOURCES, *merged]


def load_sources(paths: Iterable[Path]) -> list[BenchmarkRecord]:
    """Load records from every file; an id found in two files is an error."""
    records, seen = [], {}
    for path in paths:
        for record in load_benchmark(path):
            if record.id in seen:
                raise BenchmarkFormatError(
                    f"id {record.id!r} is in both {seen[record.id]} and {path.name}"
                )
            seen[record.id] = path.name
            records.append(record)
    return records


def _pick(
    candidates: Sequence[BenchmarkRecord],
    chosen: dict[str, BenchmarkRecord],
    randomness: random.Random,
) -> BenchmarkRecord | None:
    """Pick a not-yet-chosen candidate, preferring schemas not used yet."""
    remaining = [r for r in candidates if r.id not in chosen]
    used = {r.schema for r in chosen.values()}
    fresh = [r for r in remaining if r.schema not in used]
    pool = fresh or remaining
    return randomness.choice(pool) if pool else None


def _add(chosen: dict[str, BenchmarkRecord], record: BenchmarkRecord | None) -> None:
    """Add record to chosen unless it is None."""
    if record is not None:
        chosen[record.id] = record


def _spread_patterns(
    records: Sequence[BenchmarkRecord],
    chosen: dict[str, BenchmarkRecord],
    randomness: random.Random,
    per_pattern: int,
) -> None:
    """Add up to per_pattern records for every pattern."""
    for pattern in range(1, 17):
        with_pattern = [r for r in records if pattern in r.patterns]
        already = sum(1 for r in chosen.values() if pattern in r.patterns)
        for _ in range(max(0, per_pattern - already)):
            _add(chosen, _pick(with_pattern, chosen, randomness))


def _spread_schemas(
    records: Sequence[BenchmarkRecord],
    chosen: dict[str, BenchmarkRecord],
    randomness: random.Random,
    min_schemas: int,
) -> None:
    """Add records from unused schemas until min_schemas are covered."""
    while len({r.schema for r in chosen.values()}) < min_schemas:
        used = {r.schema for r in chosen.values()}
        fresh = [r for r in records if r.schema not in used]
        if not fresh:
            return
        _add(chosen, randomness.choice(fresh))


def choose_smoke(
    records: Iterable[BenchmarkRecord],
    size: int = SMOKE_SIZE,
    seed: int = SMOKE_SEED,
    per_pattern: int = PER_PATTERN,
    min_schemas: int = MIN_SCHEMAS,
) -> list[str]:
    """Return the sorted ids of a small, spread-out subset.

    Skips needs_review records. Picks per_pattern records for every pattern
    (or all there are), then records from new schemas until min_schemas, then
    random records up to size. The same seed always gives the same ids.
    """
    usable = sorted((r for r in records if not r.needs_review), key=lambda r: r.id)
    randomness = random.Random(seed)
    chosen: dict[str, BenchmarkRecord] = {}
    _spread_patterns(usable, chosen, randomness, per_pattern)
    _spread_schemas(usable, chosen, randomness, min_schemas)
    rest = [r for r in usable if r.id not in chosen]
    randomness.shuffle(rest)
    for record in rest[: max(0, size - len(chosen))]:
        _add(chosen, record)
    return sorted(chosen)


def full_ids(records: Iterable[BenchmarkRecord]) -> list[str]:
    """Return the sorted ids of every record."""
    return sorted(record.id for record in records)


def check_subset(subset: Subset, records: Iterable[BenchmarkRecord]) -> None:
    """Raise BenchmarkFormatError if any subset id is not in the records."""
    known = {record.id for record in records}
    missing = [record_id for record_id in subset.ids if record_id not in known]
    if missing:
        raise BenchmarkFormatError(
            f"subset {subset.name!r} has {len(missing)} unknown ids, e.g. {missing[:3]}"
        )


def select_by_ids(
    records: Iterable[BenchmarkRecord], ids: Iterable[str]
) -> list[BenchmarkRecord]:
    """Return the records with the given ids, in the order of ids."""
    by_id = {record.id: record for record in records}
    return [by_id[record_id] for record_id in ids]


def write_subset(subset: Subset, path: Path) -> None:
    """Write a subset as JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(subset) | {"ids": list(subset.ids), "sources": list(subset.sources)}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def load_subset(path: Path) -> Subset:
    """Read a subset file; a malformed file raises BenchmarkFormatError."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Subset(
            data["name"], data["seed"], tuple(data["sources"]), tuple(data["ids"])
        )
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise BenchmarkFormatError(
            f"{path.name} is not a subset file: {error}"
        ) from error


def describe(subset: Subset, records: Iterable[BenchmarkRecord]) -> str:
    """Return the subset's size, schema count and records per pattern."""
    chosen = select_by_ids(records, subset.ids)
    patterns = Counter(p for record in chosen for p in record.patterns)
    spread = ", ".join(f"{p}:{patterns[p]}" for p in range(1, 17) if patterns[p])
    schemas = len({record.schema for record in chosen})
    return f"{subset.name}: {len(chosen)} records, {schemas} schemas; {spread}"


def main(arguments: list[str] | None = None) -> None:
    """Write the smoke and full subsets and print what they hold."""
    parser = argparse.ArgumentParser(description="Write benchmark subsets.")
    parser.add_argument("--benchmark", type=Path, action="append")
    parser.add_argument("--seed", type=int, default=SMOKE_SEED)
    parser.add_argument("--size", type=int, default=SMOKE_SIZE)
    parser.add_argument("--out", type=Path, default=SUBSET_DIRECTORY)
    options = parser.parse_args(arguments)
    paths = options.benchmark or default_sources()
    records = load_sources(paths)
    sources = tuple(path.name for path in paths)
    smoke = choose_smoke(records, options.size, options.seed)
    for subset in (
        Subset("smoke", options.seed, sources, tuple(smoke)),
        Subset("full", None, sources, tuple(full_ids(records))),
    ):
        write_subset(subset, options.out / f"{subset.name}.json")
        print(describe(subset, records))


if __name__ == "__main__":
    main()
