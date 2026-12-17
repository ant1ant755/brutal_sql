"""Tests for the compare-group operator's form 2, column against column (ANT-101)."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.graph import (
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    MirrorSource,
)
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.operators import (
    CompareGroupOperator,
    WhereOperator,
    column_hint,
)
from brutal_sql.runtime.operators.test_where import where_parameters

SALARY_QUESTION = "employee with salary greater than managers salary"
MAPPING = tuple(
    (column, column) for column in ("id", "salary", "bonus", "hired_at", "name")
)
MANAGERS_JOIN = (
    'JOIN "staff"."employee" AS "managers" ON "managers"."id" = '
    '"employee"."manager_id"'
)


def staff_attributes() -> list[EntityAttribute]:
    """Return the columns employee and its mirror share."""
    return [
        EntityAttribute("id", "id", ColumnRole.KEY),
        EntityAttribute("salary", "salary", ColumnRole.MEASURE),
        EntityAttribute("bonus", "bonus", ColumnRole.MEASURE),
        EntityAttribute("hired_at", "hired_at", ColumnRole.DATE),
        EntityAttribute("name", "name", ColumnRole.CATEGORY),
    ]


def staff_graph() -> Graph:
    """Return employee (salary, bonus, hired_at, name) and its mirror managers."""
    manager_id = EntityAttribute("manager_id", "manager_id", ColumnRole.KEY)
    employee = EntityNode(
        "employee", [*staff_attributes(), manager_id], primary_key=("id",)
    )
    source = MirrorSource("employee", "manager_id", "id", MAPPING)
    managers = EntityNode("managers", staff_attributes(), mirror_of=source)
    return Graph("staff", [employee, managers])


OPERATOR = CompareGroupOperator(staff_graph())


def staff_candidate(*columns: str) -> Candidate:
    """Return employee JOIN managers showing the given "table.column"s."""
    selected = ", ".join('"{}"."{}"'.format(*column.split(".")) for column in columns)
    return Candidate(
        candidate_id=f"employee+managers/v{len(columns)}/r:employee",
        sentence="employee reports to managers.",
        sql_template=f'SELECT {selected}\nFROM "staff"."employee" AS "employee"\n'
        + MANAGERS_JOIN,
        slots=(),
        tree_key="employee+managers",
        shape_id="",
        output_columns=columns,
    )


SALARIES = staff_candidate("employee.id", "employee.salary", "managers.salary")


def column_parameters(question: str) -> dict[str, object]:
    """Return the form 2 hint of the question's WHERE comparison."""
    where = next(h for h in read_hints(question) if h.operator == "where")
    return {"hint": column_hint(where), "question": question}


def test_employee_salary_greater_than_managers_salary() -> None:
    compared, values = OPERATOR.apply_with_values(
        SALARIES, column_parameters(SALARY_QUESTION)
    )
    assert compared.sql_template.split("\n")[-1] == (
        'WHERE "employee"."salary" > "managers"."salary"'
    )
    assert compared.sentence == (
        "employee reports to managers, with salary greater than managers salary."
    )
    assert values == {} and compared.output_columns == SALARIES.output_columns
    assert compared.candidate_id == f"{SALARIES.candidate_id}+compare_group"


@pytest.mark.parametrize(
    ("question", "condition"),
    [
        (
            "managers with salary less than employee salary",
            '"managers"."salary" < "employee"."salary"',
        ),
        (
            "employees with salary at least their manager's salary",
            '"employee"."salary" >= "managers"."salary"',
        ),
        (
            "employee with salary equal to manager salary",
            '"employee"."salary" = "managers"."salary"',
        ),
    ],
)
def test_the_sides_and_comparison_follow_the_question(
    question: str, condition: str
) -> None:
    compared = OPERATOR.apply(SALARIES, column_parameters(question))
    assert compared.sql_template.endswith(f"WHERE {condition}")


def test_a_date_is_compared_with_the_same_date() -> None:
    hired = staff_candidate("employee.id", "employee.hired_at", "managers.hired_at")
    question = "employee with hired at before managers hired at"
    compared = OPERATOR.apply(hired, column_parameters(question))
    assert compared.sql_template.endswith(
        'WHERE "employee"."hired_at" < "managers"."hired_at"'
    )


def test_added_after_where_and_its_values_are_kept() -> None:
    question = "employee with bonus at least 5 and salary greater than managers salary"
    both = staff_candidate("employee.bonus", "employee.salary", "managers.salary")
    filtered, values = WhereOperator(staff_graph()).apply_with_values(
        both, where_parameters(question, staff_graph())
    )
    hints = [h for h in read_hints(question) if h.operator == "where"]
    parameters = {"hint": column_hint(hints[-1]), "question": question}
    compared = OPERATOR.apply(filtered, parameters)
    assert compared.sql_template.endswith(
        '{op1} {value1} AND "employee"."salary" > "managers"."salary"'
    )
    assert values == {"value1": 5} and compared.value_slots == filtered.value_slots


def test_columns_of_different_types_are_never_compared() -> None:
    cases = [
        (
            ("employee.salary", "managers.hired_at"),
            "salary greater than managers hired at",
        ),
        (
            ("employee.hired_at", "managers.salary"),
            "hired at greater than managers salary",
        ),
        (("employee.name", "managers.name"), "name greater than managers name"),
        (("employee.id", "managers.id"), "id greater than managers id"),
        (("employee.salary", "managers.name"), "salary equal to managers name"),
    ]
    for columns, words in cases:
        candidate = staff_candidate(*columns)
        parameters = column_parameters(f"employee with {words}")
        assert OPERATOR.applies_to(candidate, parameters) is False, words


def test_two_measures_of_different_names_are_not_compared() -> None:
    mixed = staff_candidate("employee.salary", "managers.bonus")
    question = "employee with salary greater than managers bonus"
    assert OPERATOR.applies_to(mixed, column_parameters(question)) is False


def test_an_average_of_the_right_side_is_not_a_row_value() -> None:
    question = "employee with salary greater than the average managers salary"
    assert OPERATOR.applies_to(SALARIES, column_parameters(question)) is False


def test_earning_more_than_their_manager_compares_the_only_pair() -> None:
    question = "employees earning more than their manager"
    compared = OPERATOR.apply(SALARIES, column_parameters(question))
    assert compared.sql_template.endswith(
        'WHERE "employee"."salary" > "managers"."salary"'
    )
    assert compared.sentence.endswith("with salary greater than managers salary.")


def test_an_unnamed_comparison_needs_one_pair_and_both_tables() -> None:
    two_pairs = staff_candidate(
        "employee.salary", "managers.salary", "employee.bonus", "managers.bonus"
    )
    for candidate, question in (
        (two_pairs, "employees earning more than their manager"),
        (SALARIES, "staff earning more than their manager"),
        (SALARIES, "employees earning more than the average manager"),
        (SALARIES, "employees earning more than 5000"),
    ):
        parameters = column_parameters(question)
        assert OPERATOR.applies_to(candidate, parameters) is False, question


@pytest.mark.parametrize(
    "question",
    [
        "employee with salary greater than 50000",
        "employee with salary greater than managers",
        "employee greater than managers salary",
        "employee with salary greater than salary of employee managers",
    ],
)
def test_unclear_sides_are_not_compared(question: str) -> None:
    assert OPERATOR.applies_to(SALARIES, column_parameters(question)) is False


def test_a_left_joined_column_is_not_compared() -> None:
    left = dataclasses.replace(
        SALARIES, sql_template=SALARIES.sql_template.replace("\nJOIN", "\nLEFT JOIN")
    )
    assert left.sql_template.split("\n")[-1].startswith("LEFT JOIN")
    parameters = column_parameters(SALARY_QUESTION)
    assert OPERATOR.applies_to(left, parameters) is False
