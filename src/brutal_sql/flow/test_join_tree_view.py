"""Unit tests for the data behind the "Join trees" page (no database)."""

from pathlib import Path

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.join_tree_view import (
    INNER_ONLY_LABEL,
    group_trees,
    leave_out_tables,
    read_annotations,
    tree_type_label,
)
from brutal_sql.graph import find_spanning_trees, generate_join_variants
from brutal_sql.graph.test_join_tree import make_graph
from brutal_sql.graph.test_mirror_join_trees import make_staff_graph

SETTINGS = ConnectionSettings(
    host="127.0.0.1", port=5432, database="db", schema_name="shop"
)


def test_leaving_out_every_table_is_rejected() -> None:
    with pytest.raises(ProcessingError, match="cannot leave out"):
        leave_out_tables(make_staff_graph(), ["employee"])


def test_blank_names_are_ignored() -> None:
    graph = make_graph()
    leave_out_tables(graph, ["", "  "])
    assert len(graph.nodes) == 4


def test_an_unknown_table_is_rejected() -> None:
    with pytest.raises(ProcessingError, match="'nope' is not in schema"):
        leave_out_tables(make_graph(), ["nope"])


def test_type_labels() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    labels = {tree_type_label(v) for v in generate_join_variants(graph, tree)}
    assert labels == {INNER_ONLY_LABEL, "LEFT", "ANTI", "SEMI"}


def test_groups_are_sorted_by_size_then_label() -> None:
    graph = make_graph()
    trees = [
        variant
        for tables in (["customers", "orders"], ["orders"])
        for tree in find_spanning_trees(graph, tables)
        for variant in generate_join_variants(graph, tree)
    ]
    groups = group_trees(trees)
    assert list(groups)[0] == (1, INNER_ONLY_LABEL)
    assert sum(len(group) for group in groups.values()) == len(trees)
    assert group_trees([]) == {}


def test_reading_an_annotations_file(tmp_path: Path) -> None:
    path = tmp_path / "a.json"
    path.write_text(
        '{"format_version": 1, "schema_name": "shop", ' '"tables": {}, "edges": {}}'
    )
    assert read_annotations(SETTINGS, path)["schema_name"] == "shop"


def test_a_missing_annotations_file_is_a_processing_error(tmp_path: Path) -> None:
    with pytest.raises(ProcessingError, match="could not read annotations file"):
        read_annotations(SETTINGS, tmp_path / "missing.json")


def test_invalid_annotations_json_is_a_processing_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not json")
    with pytest.raises(ProcessingError, match="'bad.json'"):
        read_annotations(SETTINGS, path)
