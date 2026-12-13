"""Definition of done for ANT-90 on joins_shop: every new candidate runs.

The annotated joins_shop is extended with its derived nodes and every new
M4 candidate is run once, wrapped in LIMIT 1 (see test_derived_probes):

* each candidate build_candidates makes at DERIVED_DEFAULT_CAPS on a tree
  with a derived node, with SUM in every AGG slot;
* each value-slot variant of a derived tree, filled with "> 0";
* both recursive templates, with a key that has rows;
* for errors only, the join SQL of the derived trees left out of the
  candidates (AGG-slot summaries, until M5).

Coverage rows are inserted inside the test's transaction and rolled back,
as in M1.31, so the base seed and the tests that pin it stay as they are:
the M1.31 rows plus SEED_GAP_ROWS below. With them, the only empty
candidates are the structurally empty ones (test_contradicting_trees): a
summary and its own source joined with opposite needs. Those return no row
on any data; dropping them from candidate_trees changes the pinned
CANDIDATE_COUNT of an existing test and waits for approval.

Seed rows added for the derived trees (and the trees they serve):

- customer 7 "Gus" with order 15 (5.00, no items) and complaint 1003 about
  it, filed by customer 6 "Fay", who has no order: a customer with no
  complaint whose order has one; a complaint by a customer with no order;
  a customer whose orders total more than 0 but none has items.
- complaint 1004 by Alice with no order: a customer with orders and a
  complaint about no order.

The full run takes about 55 s (over 30 s: about 145,000 queries). Never
skipped: start the database with `docker compose up -d`.
"""

import dataclasses
from collections.abc import Iterator
from typing import NamedTuple

import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError

from brutal_sql.candidates import candidate_trees
from brutal_sql.conftest import JOINS_SHOP_SCHEMA
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.credential_masking import mask_credentials
from brutal_sql.flow import find_all_join_variants, tree_key_text
from brutal_sql.flow.derived_defaults import (
    DERIVED_DEFAULT_CAPS,
    extend_with_derived_nodes,
)
from brutal_sql.flow.test_contradicting_trees import is_always_empty
from brutal_sql.flow.test_derived_probes import (
    Probe,
    deferred_probes,
    derived_trees,
    new_candidate_probes,
    recursive_probes,
    tree_probes,
    value_slot_probes,
)
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.flow.test_no_empty_trees_postgres import COVERAGE_ROWS
from brutal_sql.graph import Graph
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

SCHEMA = JOINS_SHOP_SCHEMA
SEED_GAP_ROWS = [
    f"INSERT INTO {SCHEMA}.customer VALUES (6, 'Fay', 'NL'), (7, 'Gus', 'PT')",
    f"INSERT INTO {SCHEMA}.orders VALUES (15, 7, '2026-04-05', 5.00)",
    f"INSERT INTO {SCHEMA}.complaints VALUES (1003, 6, 15, '2026-04-06'),"
    " (1004, 1, NULL, '2026-04-04')",
]

BASE_SEED_GAPS = 15
"""Trees and value-slot variants empty with only the M1.31 rows, not structural."""
STRUCTURAL_TREES = 69
"""Candidate trees where a summary and its own source disagree."""
STRUCTURAL_CANDIDATES = 4_523
"""Candidates on those trees that return no row, of the 5,046 built on them.

The others are aggregations without GROUP BY, which give one row of NULLs or
zeros. Dropping the 69 trees in candidate_trees would take the extended
joins_shop from 184,320 candidates to 179,274.
"""
STRUCTURAL_VALUE_SLOTS = 110
"""Value-slot variants on such trees, also always empty."""


class RunOutcome(NamedTuple):
    """What one pass over the probes found."""

    probes: list[Probe]
    ran: int
    failures: list[str]
    empty: list[Probe]


@pytest.fixture(scope="module")
def extended(joins_shop_schema: ConnectionSettings) -> Graph:
    return extend_with_derived_nodes(annotated_shop(joins_shop_schema))


@pytest.fixture(scope="module")
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    with open_connection(joins_shop_schema) as open_one:
        yield open_one


@pytest.fixture(scope="module")
def outcome(
    extended: Graph, connection: Connection, joins_shop_schema: ConnectionSettings
) -> RunOutcome:
    probes = new_candidate_probes(extended, DERIVED_DEFAULT_CAPS)
    return run_with_seed_rows(connection, probes, joins_shop_schema)


def failure(probe: Probe, error: Exception, settings: ConnectionSettings) -> str:
    """A failure message with the probe's label, its SQL and masked driver text."""
    detail = mask_credentials(str(error), settings)
    return f"{probe.label} failed:\n{probe.sql}\n{detail}"


def run_probes(
    connection: Connection,
    probes: list[Probe],
    settings: ConnectionSettings,
    seed_rows: list[str],
) -> RunOutcome:
    """Run each distinct query once; return the failures and the empty probes.

    seed_rows are expected to be in the open transaction already; after a
    failed query the transaction is rolled back and they are inserted again.
    """
    failures: list[str] = []
    empty, seen = [], {}
    for probe in probes:
        key = (probe.sql, tuple(sorted(probe.parameters.items())))
        if key not in seen:
            seen[key] = has_a_row(connection, probe)
        if isinstance(seen[key], SQLAlchemyError):
            failures.append(failure(probe, seen[key], settings))
            connection.rollback()
            insert_rows(connection, seed_rows)
            seen[key] = None
        elif seen[key] is False:
            empty.append(probe)
    return RunOutcome(probes, len(seen), failures, empty)


def has_a_row(connection: Connection, probe: Probe) -> bool | SQLAlchemyError:
    """True if the probe returns a row, False if none, the error if it fails."""
    sql = f"SELECT * FROM ({probe.sql}) AS probe LIMIT 1"
    try:
        rows = connection.exec_driver_sql(sql, probe.parameters or None).fetchall()
    except SQLAlchemyError as error:
        return error
    return bool(rows)


def insert_rows(connection: Connection, rows: list[str]) -> None:
    """Run each INSERT statement in the open transaction."""
    for statement in rows:
        connection.exec_driver_sql(statement)


def run_with_seed_rows(
    connection: Connection, probes: list[Probe], settings: ConnectionSettings
) -> RunOutcome:
    """Insert the coverage rows, run the probes, then roll everything back."""
    seed_rows = COVERAGE_ROWS + SEED_GAP_ROWS
    try:
        insert_rows(connection, seed_rows)
        return run_probes(connection, probes, settings, seed_rows)
    finally:
        connection.rollback()


def test_every_new_candidate_runs(outcome: RunOutcome) -> None:
    summary = "\n\n".join(outcome.failures[:5])
    assert outcome.failures == [], f"{len(outcome.failures)} failed:\n{summary}"
    assert outcome.ran > 100_000


def test_every_left_out_derived_tree_runs(
    extended: Graph, connection: Connection, joins_shop_schema: ConnectionSettings
) -> None:
    probes = deferred_probes(extended, DERIVED_DEFAULT_CAPS.max_tables)
    try:
        result = run_probes(connection, probes, joins_shop_schema, [])
    finally:
        connection.rollback()
    assert result.failures == [], "\n\n".join(result.failures[:5])
    assert result.ran == len(probes) > 1_000


def structural_keys(graph: Graph, probes: list[Probe]) -> set[str]:
    """Tree keys of the probes whose tree is structurally empty."""
    trees = find_all_join_variants(graph, DERIVED_DEFAULT_CAPS.max_tables)
    by_key = {tree_key_text(tree): tree for tree in trees}
    keys = {probe.tree_key for probe in probes if probe.tree_key in by_key}
    return {key for key in keys if is_always_empty(graph, by_key[key])}


def test_only_structurally_empty_candidates_return_no_row(
    extended: Graph, outcome: RunOutcome
) -> None:
    empty = {probe.tree_key for probe in outcome.empty}
    structural = structural_keys(extended, outcome.probes)
    assert sorted(empty - structural) == [], "\n".join(sorted(empty - structural))
    assert structural <= empty


def test_the_structurally_empty_candidates_are_counted(
    extended: Graph, outcome: RunOutcome
) -> None:
    structural = structural_keys(extended, outcome.probes)
    candidates = [p for p in outcome.probes if is_candidate(p)]
    trees = {p.tree_key for p in candidates} & structural
    empty = [p for p in outcome.empty if is_candidate(p)]
    on_trees = [p for p in candidates if p.tree_key in trees]
    assert (len(candidates), len(on_trees)) == (144_780, 5_046)
    assert (len(trees), len(empty)) == (STRUCTURAL_TREES, STRUCTURAL_CANDIDATES)
    assert len(outcome.empty) - len(empty) == STRUCTURAL_VALUE_SLOTS


def is_candidate(probe: Probe) -> bool:
    """True for a build_candidates candidate, not a value slot or recursive one."""
    return "/value:" not in probe.label and not probe.label.startswith("recursive/")


def test_without_the_new_rows_the_seed_gaps_show(
    extended: Graph, connection: Connection, joins_shop_schema: ConnectionSettings
) -> None:
    max_tables = DERIVED_DEFAULT_CAPS.max_tables
    every = derived_trees(extended, find_all_join_variants(extended, max_tables))
    trees = derived_trees(extended, candidate_trees(extended, max_tables))
    probes = tree_probes(extended, trees) + value_slot_probes(extended, every)
    probes += recursive_probes(extended)
    try:
        insert_rows(connection, COVERAGE_ROWS)
        result = run_probes(connection, probes, joins_shop_schema, COVERAGE_ROWS)
    finally:
        connection.rollback()
    structural = structural_keys(extended, probes)
    gaps = [p.label for p in result.empty if p.tree_key not in structural]
    assert len(gaps) == BASE_SEED_GAPS, gaps


def test_a_failure_names_the_probe_and_sql_but_no_credentials(
    joins_shop_schema: ConnectionSettings,
) -> None:
    settings = dataclasses.replace(
        joins_shop_schema, username="FAKE_USER_6T1", password="FAKE_PASS_9K3"
    )
    probe = Probe("tree/v0/r:customer", "tree", "SELECT 1", {})
    error = SQLAlchemyError("login failed for FAKE_USER_6T1 with FAKE_PASS_9K3")
    message = failure(probe, error, settings)
    leaked = "FAKE_USER_6T1" in message or "FAKE_PASS_9K3" in message
    assert not leaked, "the failure message shows a database credential"
    assert "tree/v0/r:customer" in message and "SELECT 1" in message


def test_seed_rows_are_rolled_back(
    connection: Connection, joins_shop_schema: ConnectionSettings
) -> None:
    run_with_seed_rows(connection, [], joins_shop_schema)
    count = connection.exec_driver_sql(
        f"SELECT COUNT(*) FROM {SCHEMA}.customer"
    ).scalar_one()
    assert count == 3
