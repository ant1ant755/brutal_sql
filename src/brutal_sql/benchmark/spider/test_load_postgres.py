"""Unit tests for the Spider loader's helpers (no database needed)."""

import pytest

from brutal_sql.benchmark.environment import settings_from_environment
from brutal_sql.benchmark.spider.load_postgres import (
    FailedKey,
    LoadReport,
    format_report,
    quote_identifier,
    schema_name_for,
)
from brutal_sql.errors import ProcessingError


def test_quote_identifier_doubles_quotes() -> None:
    assert quote_identifier("official_ratings_(millions)") == (
        '"official_ratings_(millions)"'
    )
    assert quote_identifier('a"b') == '"a""b"'


def test_schema_name_for_lowercases_db_id() -> None:
    assert schema_name_for("cre_Doc_Template_Mgt") == "spider_cre_doc_template_mgt"


def test_format_report_lists_counts_failures_and_type_changes() -> None:
    report = LoadReport(
        "car_1",
        6,
        890,
        9,
        (FailedKey("foreign key a(x) -> b(y)", "no unique constraint"),),
        ("a.x: text -> bigint (foreign key)",),
    )
    assert format_report([report]) == (
        "car_1: 6 tables, 890 rows, 9 keys added, 1 keys failed\n"
        "  FAILED foreign key a(x) -> b(y): no unique constraint\n"
        "  type a.x: text -> bigint (foreign key)"
    )


def test_format_report_of_nothing_is_empty() -> None:
    assert format_report([]) == ""


def test_settings_from_environment_reads_postgres_keys() -> None:
    settings = settings_from_environment(
        {"POSTGRES_DB": "db", "POSTGRES_USER": "u-secret", "POSTGRES_PASSWORD": "p"}
    )
    assert (settings.database, settings.port) == ("db", 5432)


def test_settings_from_environment_names_missing_keys_only() -> None:
    with pytest.raises(ProcessingError) as raised:
        settings_from_environment({"POSTGRES_USER": "u-secret"})
    message = str(raised.value)
    assert "POSTGRES_DB" in message and "POSTGRES_PASSWORD" in message
    leaks_user = "u-secret" in message
    assert not leaks_user, "error message must not echo a credential"
