"""Input checks of the read-only user setup and check (ANT-125); no database."""

import dataclasses

import psycopg
import pytest

from brutal_sql.db import read_only_user
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.least_privilege import require_least_privilege
from brutal_sql.db.read_only_user import (
    ReadOnlyUserError,
    ensure_read_only_user,
    main,
)
from brutal_sql.errors import ProcessingError

ADMIN = ConnectionSettings(
    "127.0.0.1", 1, "no_database", "shop", username="admin-x", password="admin-pw"
)
READER = dataclasses.replace(ADMIN, username="reader-x", password="reader-pw")
SECRETS = ("admin-x", "admin-pw", "reader-x", "reader-pw")


def setup_error(admin: object, reader: object, schemas: object) -> str:
    """Return the message of the ReadOnlyUserError ensure_read_only_user raises."""
    with pytest.raises(ReadOnlyUserError) as raised:
        ensure_read_only_user(admin, reader, schemas)
    message = str(raised.value)
    leaked = any(secret in message for secret in SECRETS)
    assert not leaked, "the error must not hold a database username or password"
    return message


def test_the_error_is_a_processing_error() -> None:
    assert issubclass(ReadOnlyUserError, ProcessingError)


@pytest.mark.parametrize("admin, reader", [("x", READER), (ADMIN, None)])
def test_settings_must_be_connection_settings(admin: object, reader: object) -> None:
    assert "ConnectionSettings" in setup_error(admin, reader, ["shop"])


@pytest.mark.parametrize(
    "admin, reader",
    [
        (dataclasses.replace(ADMIN, username=None), READER),
        (ADMIN, dataclasses.replace(READER, username=None)),
        (ADMIN, dataclasses.replace(READER, password=None)),
    ],
)
def test_settings_must_hold_credentials(
    admin: ConnectionSettings, reader: ConnectionSettings
) -> None:
    assert "credentials" in setup_error(admin, reader, ["shop"])


def test_the_reader_must_not_be_the_admin() -> None:
    reader = dataclasses.replace(ADMIN, password="other")
    assert "must not be the admin" in setup_error(ADMIN, reader, ["shop"])


def test_both_must_name_the_same_database() -> None:
    reader = dataclasses.replace(READER, database="other_database")
    assert "same database" in setup_error(ADMIN, reader, ["shop"])


def test_a_remote_database_is_refused() -> None:
    admin = dataclasses.replace(ADMIN, host="db.example.com")
    reader = dataclasses.replace(READER, host="db.example.com")
    assert "only set up on a local database" in setup_error(admin, reader, ["shop"])


@pytest.mark.parametrize("schemas", ["shop", [], None, ["shop", " "], [3]])
def test_schemas_must_be_names(schemas: object) -> None:
    assert "schema" in setup_error(ADMIN, READER, schemas)


def test_an_unreachable_database_fails_masked() -> None:
    """Port 1 refuses the connection; the error names host, port and database."""
    message = setup_error(ADMIN, READER, ["shop"])
    assert "127.0.0.1:1/no_database" in message


def test_the_check_refuses_non_settings() -> None:
    with pytest.raises(ReadOnlyUserError, match="ConnectionSettings"):
        require_least_privilege("postgresql://somewhere")


def test_the_check_on_an_unreachable_database_fails_masked() -> None:
    with pytest.raises(ReadOnlyUserError) as raised:
        require_least_privilege(READER)
    leaked = any(secret in str(raised.value) for secret in SECRETS)
    assert not leaked, "the error must not hold a database username or password"


def test_main_without_a_schema_prints_the_usage(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([]) == 2
    assert "usage" in capsys.readouterr().out


def test_main_reports_an_error_without_credentials(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        read_only_user, "connection_settings_from_environment", lambda schema: ADMIN
    )
    monkeypatch.setattr(
        read_only_user, "require_read_only_settings", lambda schema: READER
    )
    assert main(["shop"]) == 1
    printed = capsys.readouterr()
    text = printed.out + printed.err
    assert "error:" in printed.err
    leaked = any(secret in text for secret in SECRETS)
    assert not leaked, "the output must not hold a database username or password"


def test_main_reports_success_with_the_database_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[tuple] = []
    monkeypatch.setattr(
        read_only_user, "connection_settings_from_environment", lambda schema: ADMIN
    )
    monkeypatch.setattr(
        read_only_user, "require_read_only_settings", lambda schema: READER
    )
    monkeypatch.setattr(
        read_only_user, "ensure_read_only_user", lambda *args: calls.append(args)
    )
    assert main(["shop", "sales"]) == 0
    assert calls == [(ADMIN, READER, ["shop", "sales"])]
    out = capsys.readouterr().out
    assert "127.0.0.1:1/no_database" in out and "shop, sales" in out
    leaked = any(secret in out for secret in SECRETS)
    assert not leaked, "the output must not hold a database username or password"


def test_mask_every_credential_leaves_no_part_of_a_longer_name() -> None:
    admin = dataclasses.replace(ADMIN, username="shop", password="pw-one")
    reader = dataclasses.replace(READER, username="shop_reader", password="pw-two")
    text = 'role "shop_reader" and "shop" with pw-one, pw-two'
    masked = read_only_user.mask_every_credential(text, admin, reader)
    assert masked == 'role "***" and "***" with ***, ***', "no secret should remain"


def test_mask_every_credential_masks_url_credentials() -> None:
    masked = read_only_user.mask_every_credential("postgresql://u:p@h/db", READER)
    assert masked == "postgresql://***@h/db", "URL credentials should be masked"


def test_driver_failure_masks_a_message_with_no_sqlstate() -> None:
    error = psycopg.OperationalError(
        'password authentication failed for user "reader-x" (admin-x, reader-pw)'
    )
    failure = read_only_user.driver_failure("connecting", error, ADMIN, READER)
    message = str(failure)
    assert message.startswith("connecting on 127.0.0.1:1/no_database failed")
    assert "OperationalError (SQLSTATE None)" in message
    leaked = any(secret in message for secret in SECRETS)
    assert not leaked, "the error must not hold a database username or password"


def test_driver_failure_keeps_a_message_with_no_secret() -> None:
    error = psycopg.errors.InsufficientPrivilege("permission denied for schema x")
    failure = read_only_user.driver_failure("granting", error, ADMIN)
    assert "SQLSTATE 42501" in str(failure)
    assert "permission denied for schema x" in str(failure)
