"""extra_privileges reads a ROLE_PRIVILEGES row (ANT-125); no database."""

import pytest

from brutal_sql.db.read_only_errors import ReadOnlyUserError
from brutal_sql.db.role_privileges import extra_privileges

NO_FLAGS = (False,) * 8


def test_a_role_with_nothing_beyond_reading_has_nothing_extra() -> None:
    assert extra_privileges((*NO_FLAGS, [], [])) == []


def test_each_flag_set_is_named() -> None:
    row = (True, False, True, False, True, True, True, True, [], [])
    assert extra_privileges(row) == [
        "SUPERUSER",
        "CREATEDB",
        "BYPASSRLS",
        "OWNS OBJECTS",
        "CAN RUN A SECURITY DEFINER FUNCTION",
        "CAN RUN A RESTRICTED BUILT-IN FUNCTION",
    ]


def test_built_in_roles_are_named_and_other_roles_only_counted() -> None:
    roles = ["pg_signal_backend", "secret_admin", "pg_write_all_data"]
    extra = extra_privileges((*NO_FLAGS, roles, []))
    assert extra == [
        "member of pg_signal_backend",
        "member of pg_write_all_data",
        "member of 1 other role",
    ]
    assert not any("secret_admin" in item for item in extra), "role name shown"


def test_several_other_roles_are_counted_in_the_plural() -> None:
    row = (*NO_FLAGS, ["a", "b"], [])
    assert extra_privileges(row) == ["member of 2 other roles"]


def test_even_pg_read_all_data_is_refused() -> None:
    row = (*NO_FLAGS, ["pg_read_all_data"], [])
    assert extra_privileges(row) == ["member of pg_read_all_data"]


def test_grants_beyond_reading_come_last() -> None:
    grants = ["EXECUTE on function", "INSERT on table"]
    row = (True, *NO_FLAGS[1:], ["pg_x"], grants)
    assert extra_privileges(row) == [
        "SUPERUSER",
        "member of pg_x",
        "EXECUTE on function",
        "INSERT on table",
    ]


def test_no_row_is_an_unknown_role() -> None:
    assert extra_privileges(None) == ["UNKNOWN ROLE"]


@pytest.mark.parametrize(
    "row",
    [(False,), (*NO_FLAGS, []), (*NO_FLAGS, [], "x"), (*NO_FLAGS, [], [], [])],
)
def test_a_row_of_another_shape_is_refused(row: tuple) -> None:
    with pytest.raises(ReadOnlyUserError, match="eight flags"):
        extra_privileges(row)
