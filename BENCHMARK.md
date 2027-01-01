# Running the benchmark

The benchmark measures how many natural-language questions brutal_sql answers
correctly, on schemas it was not tuned against. It reads question sets in the
JSONL format described in
[`src/brutal_sql/benchmark/README.md`](src/brutal_sql/benchmark/README.md):
each record carries a question, the Postgres SQL that answers it, and the rows
that SQL returns.

Two sources feed it:

| Source | Questions | Schemas | Licence |
| --- | --- | --- | --- |
| Spider 1.0 dev split | 1,034 → **935** convert cleanly, 99 rejected | 20 | CC BY-SA 4.0 |
| Hand-made | written for this project | `joins_shop` | MIT |

## What is available where

**Only the format and loader are on this branch.** The rest of the pipeline is
in open pull requests and has to be merged before the commands below will run.
Links below to `spider/SOURCE.md` resolve once #19 has landed.

| Step | Command | Lands with |
| --- | --- | --- |
| Format and loader | *(library only, no command)* | **#15 ANT-110 — here** |
| Download Spider | `python -m brutal_sql.benchmark.spider.fetch` | #19 ANT-111 |
| Load it into Postgres | `python -m brutal_sql.benchmark.spider.load_postgres` | #27 ANT-112 |
| Convert dev questions | `python -m brutal_sql.benchmark.spider.convert` | #29 ANT-113 |
| Tag records with patterns | `python -m brutal_sql.benchmark.tag_patterns <files>` | #31 ANT-114 |
| Write smoke/full subsets | `python -m brutal_sql.benchmark.subsets` | #32 ANT-115 |
| Hand-made question set | *(data only)* | #18 ANT-48 |
| **Score the answers** | **does not exist yet** | **unwritten** |

The last row is the point of the whole exercise and is the piece still missing.
Everything above it prepares question sets; nothing yet runs brutal_sql against
them and reports how many come out right. Until that is written, there is no
accuracy number for this project.

## Setup

```bash
mamba activate brutal_sql
poetry install
docker compose up -d                 # the Postgres the benchmark loads into
set -a; source .env; set +a          # POSTGRES_DB / _USER / _PASSWORD / _HOST / _PORT
```

`.env` is never committed; `.env.example` lists the keys. The loader reads
`POSTGRES_HOST` (default `127.0.0.1`) and `POSTGRES_PORT` (default `5432`), and
requires `POSTGRES_DB`, `POSTGRES_USER` and `POSTGRES_PASSWORD`.

## One-time: fetch and load Spider

```bash
poetry run python -m brutal_sql.benchmark.spider.fetch
```

Downloads `spider_data.zip` (~206 MB) into the gitignored `data/` folder and
checks it against the SHA-256 pinned in
[`spider/SOURCE.md`](src/brutal_sql/benchmark/spider/SOURCE.md). Any other file
is refused.

```bash
poetry run python -m brutal_sql.benchmark.spider.load_postgres        # 20 dev databases
poetry run python -m brutal_sql.benchmark.spider.load_postgres --all  # all 166
```

Each database becomes schema `spider_<db_id>`, dropped and recreated. A column
keeps its declared type only if every value fits, otherwise it becomes `text`.
Keys Postgres refuses are listed in the report with its reason, and the rest of
the database still loads.

## Build the question sets

```bash
poetry run python -m brutal_sql.benchmark.spider.convert
```

Rewrites each dev question's SQL for Postgres, runs it, and compares the rows
with the original SQLite database. Writes two gitignored files:

- `data/benchmark/spider_dev.jsonl` — 935 records. Where Postgres and SQLite
  disagree, the record keeps the Postgres rows and sets `needs_review` to the
  difference.
- `data/benchmark/spider_dev_rejected.jsonl` — 99 questions whose gold SQL
  fails on Postgres, each with the error and a category. These are Spider's own
  SQLite-permissive SQL (bare columns outside `GROUP BY`, `text = integer`
  comparisons, `avg(text)`), not conversion bugs.

```bash
poetry run python -m brutal_sql.benchmark.tag_patterns data/benchmark/spider_dev.jsonl
poetry run python -m brutal_sql.benchmark.subsets --benchmark data/benchmark/spider_dev.jsonl
```

`tag_patterns` fills each record's `patterns` field (1–16). `subsets` writes
`data/benchmark/subsets/smoke.json` and `full.json` as lists of record ids —
smoke is 50 records at seed `20261128` by default (`--size`, `--seed`, `--out`).

## Reading a set in code

```python
from pathlib import Path
from brutal_sql.benchmark import filter_by, load_benchmark

records = load_benchmark(Path("data/benchmark/spider_dev.jsonl"))
hard = filter_by(records, patterns=[11, 13, 15])       # top-N, ratio, window
one_schema = filter_by(records, schema="spider_concert_singer")
```

`load_benchmark` validates every line and names the file and line number on any
problem: a missing field, an unknown `source`, a pattern number outside 1–16, a
duplicate id, or malformed JSON. `filter_by` combines `source`, `schema` and
`patterns`, and rejects an unknown source or pattern rather than returning
nothing.

## Tests

```bash
poetry run pytest src/brutal_sql/benchmark      # unit tests, no database
poetry run pytest -m postgres                   # needs docker compose up -d
```

Tests are never skipped. If Postgres is not running, the Postgres tests fail.

## Licence

Spider is **CC BY-SA 4.0** and is never committed: `fetch` and `convert` write
into the gitignored `data/` folder, and anything derived from Spider keeps that
licence and carries it in its `licence` field. The repository itself is MIT, and
every committed record — including `sample_benchmark.jsonl` — is original and
MIT. Publishing a benchmark number means carrying the attribution line from
[`spider/SOURCE.md`](src/brutal_sql/benchmark/spider/SOURCE.md) with it.
