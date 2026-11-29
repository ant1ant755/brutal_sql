"""Data behind the "Join trees" page: an annotated graph and grouped trees.

Kept apart from the Streamlit code so it can be tested without a browser.
"""

from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.annotated_graph import build_annotated_graph
from brutal_sql.flow.fetch_schema_graph import fetch_schema_graph
from brutal_sql.graph import Graph, GraphError, JoinTree, JoinType
from brutal_sql.graph.annotations import annotations_from_json, draft_annotations

INNER_ONLY_LABEL = "inner only"


def read_annotations(
    settings: ConnectionSettings, annotations_path: Path | None
) -> dict[str, Any]:
    """Return the annotations in annotations_path, or a TODO draft if None.

    The draft leaves every type and verb as TODO, so the ontology check then
    lists everything still to fill in. Raises ProcessingError if the file
    can't be read or is not valid annotations JSON.
    """
    if annotations_path is None:
        return draft_annotations(fetch_schema_graph(settings))
    try:
        return annotations_from_json(annotations_path.read_text())
    except (OSError, GraphError) as error:
        raise ProcessingError(
            f"could not read annotations file {annotations_path.name!r}: {error}"
        ) from error


def load_join_graph(
    settings: ConnectionSettings,
    annotations_path: Path | None,
    left_out: Iterable[str] = (),
) -> Graph:
    """Return the schema's annotated, validated graph without left_out tables.

    Raises ProcessingError if the schema can't be read, the annotations don't
    fit, the ontology is incomplete, or a left-out table is not in the graph.
    """
    annotations = read_annotations(settings, annotations_path)
    graph = build_annotated_graph(settings, annotations)
    leave_out_tables(graph, left_out)
    return graph


def leave_out_tables(graph: Graph, tables: Iterable[str]) -> None:
    """Remove tables from graph, with any mirror node standing for them.

    Raises ProcessingError naming a table that is not in the graph, or when
    nothing would be left.
    """
    names = [name.strip() for name in tables if name.strip()]
    known = {node.name for node in graph.nodes}
    for name in names:
        if name not in known:
            raise ProcessingError(
                f"table {name!r} is not in schema {graph.schema_name!r}"
            )
    mirrors = [
        node.name
        for node in graph.nodes
        if node.mirror_of is not None and node.mirror_of.physical_table in names
    ]
    try:
        for name in [*mirrors, *[n for n in names if n not in mirrors]]:
            graph.remove_node(name)
    except GraphError as error:
        raise ProcessingError(f"cannot leave out {names!r}: {error}") from error


def tree_type_label(tree: JoinTree) -> str:
    """Return "inner only", or the outer join types of the tree, e.g. "LEFT + ANTI"."""
    outer = sorted(
        {
            edge.join_type.name
            for edge in tree.edges
            if edge.join_type is not JoinType.INNER
        }
    )
    return " + ".join(outer) if outer else INNER_ONLY_LABEL


def group_trees(trees: Iterable[JoinTree]) -> dict[tuple[int, str], list[JoinTree]]:
    """Group trees by (number of tables, type label), keeping their order."""
    groups: dict[tuple[int, str], list[JoinTree]] = defaultdict(list)
    for tree in trees:
        groups[(len(tree.tables), tree_type_label(tree))].append(tree)
    return dict(sorted(groups.items()))
