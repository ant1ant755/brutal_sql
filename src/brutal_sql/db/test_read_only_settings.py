"""Settings of the least-privilege connection from the environment (ANT-125)."""

from pathlib import Path

import pytest

from brutal_sql.db.read_only_settings import (
    READ_ONLY_PASSWORD_KEY,
    READ_ONLY_USER_KEY,
    ReadOnlyConnectionNotConfiguredError,
    read_only_settings_from_environment,
    require_read_only_settings,
)
from brutal_sql.errors import ProcessingError

KEYS = (
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    READ_ONLY_USER_KEY,
    READ_ONLY_PASSWORD_KEY,
)
ADMIN_USER, ADMIN_PASSWORD = "admin-test-user", "admin-test-secret"
READER_USER, READER_PASSWORD = "reader-test-user", "reader-test-secret"
SECRETS = (ADMIN_USER, ADMIN_PASSWORD, READER_USER, READER_PASSWORD)
ADMIN_ENV = (
    "POSTGRES_HOST=db.local\nPOSTGRES_PORT=6543\nPOSTGRES_DB=shopdb\n"
    f"POSTGRES_USER={ADMIN_USER}\nPOSTGRES_PASSWORD={ADMIN_PASSWORD}\n"
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in KEYS:
        monkeypatch.delenv(key, raising=False)


def write_env(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text)
    return path


def reader_env(tmp_path: Path) -> Path:
    return write_env(
        tmp_path,
        ADMIN_ENV
        + f"{READ_ONLY_USER_KEY}={READER_USER}\n"
        + f"{READ_ONLY_PASSWORD_KEY}='{READER_PASSWORD}'\n",
    )


def assert_no_secret(text: str) -> None:
    leaked = any(secret in text for secret in SECRETS)
    assert not leaked, "the text must not hold a database username or password"


def test_both_keys_give_the_reader_on_the_admin_database(tmp_path: Path) -> None:
    settings = read_only_settings_from_environment("shop", reader_env(tmp_path))
    assert settings is not None
    assert settings.describe_database() == "db.local:6543/shopdb"
    assert settings.schema_name == "shop"
    assert settings.username == READER_USER, "the reader user should be used"
    assert settings.password == READER_PASSWORD, "the reader password should be used"


def test_the_environment_wins_over_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(READ_ONLY_USER_KEY, "reader-from-environment")
    settings = read_only_settings_from_environment("shop", reader_env(tmp_path))
    assert settings is not None
    assert settings.username == "reader-from-environment", "environment should win"


def test_neither_key_gives_none(tmp_path: Path) -> None:
    env_file = write_env(tmp_path, ADMIN_ENV)
    assert read_only_settings_from_environment("shop", env_file) is None


def test_blank_keys_give_none(tmp_path: Path) -> None:
    text = ADMIN_ENV + f"{READ_ONLY_USER_KEY}=\n{READ_ONLY_PASSWORD_KEY}=  \n"
    assert (
        read_only_settings_from_environment("shop", write_env(tmp_path, text)) is None
    )


@pytest.mark.parametrize(
    "line, missing",
    [
        (f"{READ_ONLY_USER_KEY}={READER_USER}\n", READ_ONLY_PASSWORD_KEY),
        (f"{READ_ONLY_PASSWORD_KEY}={READER_PASSWORD}\n", READ_ONLY_USER_KEY),
    ],
)
def test_only_one_key_names_the_missing_key_and_no_value(
    tmp_path: Path, line: str, missing: str
) -> None:
    with pytest.raises(ProcessingError) as raised:
        read_only_settings_from_environment(
            "shop", write_env(tmp_path, ADMIN_ENV + line)
        )
    assert f"{missing} is not set" in str(raised.value)
    assert_no_secret(str(raised.value))


def test_the_admin_keys_are_still_required(tmp_path: Path) -> None:
    text = f"{READ_ONLY_USER_KEY}={READER_USER}\n{READ_ONLY_PASSWORD_KEY}=x\n"
    with pytest.raises(ProcessingError, match="POSTGRES_DB is not set"):
        read_only_settings_from_environment("shop", write_env(tmp_path, text))


def test_the_repr_holds_no_credentials(tmp_path: Path) -> None:
    settings = read_only_settings_from_environment("shop", reader_env(tmp_path))
    assert_no_secret(repr(settings))


def test_require_returns_the_configured_settings(tmp_path: Path) -> None:
    settings = require_read_only_settings("shop", reader_env(tmp_path))
    assert settings.username == READER_USER, "the reader user should be used"


def test_require_refuses_when_not_configured(tmp_path: Path) -> None:
    with pytest.raises(ReadOnlyConnectionNotConfiguredError) as raised:
        require_read_only_settings("shop", write_env(tmp_path, ADMIN_ENV))
    message = str(raised.value)
    assert READ_ONLY_USER_KEY in message and READ_ONLY_PASSWORD_KEY in message
    assert "python -m brutal_sql.db.read_only_user" in message
    assert_no_secret(message)
    assert issubclass(ReadOnlyConnectionNotConfiguredError, ProcessingError)
