"""A mirror node's copy of a column is no second column of a name (ANT-132)."""

from brutal_sql.graph import (
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    MirrorSource,
    TableColumn,
)
from brutal_sql.runtime.operators.ratio_group_words import (
    counts_as_owner,
    group_clause,
    group_phrase,
    group_phrase_names,
    is_shared,
    names_share,
)
from brutal_sql.runtime.operators.select_items import OutputItem

KEY, TEXT = ColumnRole.KEY, ColumnRole.TEXT
MAPPING = (("id", "id"), ("name", "name"))


def employee() -> EntityNode:
    """Return a self-referencing employee table: id, name, manager_id."""
    attributes = [
        EntityAttribute("id", "id", KEY),
        EntityAttribute("name", "name", TEXT),
        EntityAttribute("manager_id", "manager_id", KEY),
    ]
    return EntityNode("employee", attributes, primary_key=("id",))


def managers() -> EntityNode:
    """Return the mirror of employee: a copy of its id and name."""
    attributes = [EntityAttribute("id", "id", KEY), EntityAttribute("name", "name")]
    source = MirrorSource("employee", "manager_id", "id", MAPPING)
    return EntityNode("managers", attributes, primary_key=("id",), mirror_of=source)


def customer() -> EntityNode:
    """Return a customer table with a real second "name" column."""
    attributes = [EntityAttribute("id", "id", KEY), EntityAttribute("name", "name")]
    return EntityNode("customer", attributes, primary_key=("id",))


def make_graph(*nodes: EntityNode) -> Graph:
    """Return a graph of nodes."""
    return Graph("staff", list(nodes))


def name_of(table: str) -> OutputItem:
    """Return the GROUP BY output item of table.name."""
    expression = f'"{table}"."name"'
    return OutputItem(expression, expression, TableColumn(table, "name"), TEXT, "name")


STAFF = make_graph(employee(), managers())
SHOP = make_graph(employee(), managers(), customer())
COUNT = OutputItem(
    "count_employee", "COUNT", TableColumn("employee", "id"), KEY, "number of employee"
)


def test_a_mirror_copy_does_not_make_a_base_column_name_shared() -> None:
    assert not is_shared(STAFF, "name", name_of("employee"))
    assert "name" in group_phrase_names(STAFF, name_of("employee"))
    assert group_clause(STAFF, "share of employees by name", name_of("employee"))
    assert names_share(STAFF, "share of employees by name", COUNT, name_of("employee"))
    assert names_share(STAFF, "share of employees by names", COUNT, name_of("employee"))


def test_a_group_on_the_mirror_still_sees_the_base_column() -> None:
    assert is_shared(STAFF, "name", name_of("managers"))
    assert "name" not in group_phrase_names(STAFF, name_of("managers"))
    assert group_clause(STAFF, "share of managers by name", name_of("managers")) is None


def test_two_real_columns_still_share_a_bare_name() -> None:
    assert is_shared(SHOP, "name", name_of("employee"))
    assert is_shared(SHOP, "name", name_of("customer"))
    assert not names_share(
        SHOP, "share of employees by name", COUNT, name_of("employee")
    )
    assert names_share(
        SHOP, "share of employees by employee name", COUNT, name_of("employee")
    )


def test_counts_as_owner_skips_only_a_mirror_of_another_table() -> None:
    assert counts_as_owner(employee(), name_of("employee"))
    assert not counts_as_owner(managers(), name_of("employee"))
    assert not counts_as_owner(managers(), name_of("customer"))
    assert counts_as_owner(managers(), name_of("managers"))


def test_group_phrase_is_the_last_whole_phrase_or_none() -> None:
    question = "share by name, then by name"
    phrase = group_phrase(STAFF, question, name_of("employee"))
    assert phrase is not None and phrase.start() == question.rindex("by name")
    assert group_phrase(STAFF, "share by name tag", name_of("employee")) is None
    assert group_phrase(STAFF, "share of names", name_of("employee")) is None
