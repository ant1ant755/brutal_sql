"""extra_privileges reads a ROLE_PRIVILEGES row (ANT-125); no database."""

import pytest

from brutal_sql.db.read_only_errors import ReadOnlyUserError
from brutal_sql.db.role_privileges import extra_privileges

NO_FLAGS = (False, False, False, False, False, False)


def test_a_role_with_no_attribute_and_no_membership_has_nothing_extra() -> None:
    assert extra_privileges((*NO_FLAGS, [])) == []


def test_each_attribute_set_is_named() -> None:
    row = (True, False, True, False, True, True, [])
    assert extra_privileges(row) == [
        "SUPERUSER",
        "CREATEDB",
        "BYPASSRLS",
        "OWNS OBJECTS",
    ]


def test_built_in_roles_are_named_and_other_roles_only_counted() -> None:
    row = (*NO_FLAGS, ["pg_signal_backend", "secret_admin", "pg_write_all_data"])
    extra = extra_privileges(row)
    assert extra == [
        "member of pg_signal_backend",
        "member of pg_write_all_data",
        "member of 1 other role",
    ]
    assert not any("secret_admin" in item for item in extra), "role name shown"


def test_several_other_roles_are_counted_in_the_plural() -> None:
    assert extra_privileges((*NO_FLAGS, ["a", "b"])) == ["member of 2 other roles"]


def test_even_pg_read_all_data_is_refused() -> None:
    row = (*NO_FLAGS, ["pg_read_all_data"])
    assert extra_privileges(row) == ["member of pg_read_all_data"]


def test_no_row_is_an_unknown_role() -> None:
    assert extra_privileges(None) == ["UNKNOWN ROLE"]


@pytest.mark.parametrize("row", [(False,), (*NO_FLAGS, "pg_x"), (*NO_FLAGS,)])
def test_a_row_of_another_shape_is_refused(row: tuple) -> None:
    with pytest.raises(ReadOnlyUserError, match="six attribute flags"):
        extra_privileges(row)
