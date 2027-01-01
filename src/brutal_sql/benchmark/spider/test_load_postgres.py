"""Unit tests for the Spider loader's helpers (no database needed)."""

import pytest
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from brutal_sql.benchmark.environment import settings_from_environment
from brutal_sql.benchmark.spider.load_postgres import (
    FailedKey,
    LoadReport,
    _error_reason,
    format_report,
    quote_identifier,
    schema_name_for,
)
from brutal_sql.db.connection_settings import ConnectionSettings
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


def connection_settings() -> ConnectionSettings:
    """Settings whose user and password appear in the driver text below."""
    return settings_from_environment(
        {
            "POSTGRES_DB": "bench",
            "POSTGRES_USER": "u-secret",
            "POSTGRES_PASSWORD": "p-secret",
        }
    )


def test_error_reason_masks_the_user_a_driver_error_names() -> None:
    """A connection-level failure names the user; the reason must not."""
    settings = connection_settings()
    driver_text = (
        'connection to server at "127.0.0.1", port 5432 failed: FATAL: '
        'password authentication failed for user "u-secret"'
    )
    error = OperationalError(driver_text, None, Exception(driver_text))
    reason = _error_reason(error, settings)
    leaks_user = "u-secret" in reason
    leaks_password = "p-secret" in reason
    assert not leaks_user, "the reason must not echo the database user"
    assert not leaks_password, "the reason must not echo the database password"
    assert "***" in reason


def test_error_reason_keeps_a_reason_that_names_no_credential() -> None:
    """A refused key is reported as it is, first line only."""
    settings = connection_settings()
    driver_text = (
        'duplicate key value violates unique constraint "pk_singer"\n' "DETAIL: x"
    )
    reason = _error_reason(SQLAlchemyError(driver_text), settings)
    assert reason == 'duplicate key value violates unique constraint "pk_singer"'
