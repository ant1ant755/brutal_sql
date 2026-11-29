"""Tests for connection settings from the environment or a .env file."""

from pathlib import Path

import pytest

from brutal_sql.db.environment import (
    connection_settings_from_environment,
    read_env_file,
)
from brutal_sql.errors import ProcessingError

KEYS = (
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
)
SECRET_USER, SECRET_PASSWORD = "env-test-user", "env-test-secret"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in KEYS:
        monkeypatch.delenv(key, raising=False)


def write_env(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text)
    return path


def full_env(tmp_path: Path) -> Path:
    return write_env(
        tmp_path,
        "# comment\nPOSTGRES_DB=shopdb\n"
        f"POSTGRES_USER='{SECRET_USER}'\nPOSTGRES_PASSWORD=\"{SECRET_PASSWORD}\"\n",
    )


def test_read_env_file_skips_comments_and_strips_quotes(tmp_path: Path) -> None:
    values = read_env_file(full_env(tmp_path))
    assert values["POSTGRES_DB"] == "shopdb"
    assert values["POSTGRES_USER"] == SECRET_USER, "quotes should be stripped"


def test_read_env_file_of_a_missing_file_is_empty(tmp_path: Path) -> None:
    assert read_env_file(tmp_path / "missing.env") == {}


def test_settings_come_from_the_file_with_defaults(tmp_path: Path) -> None:
    settings = connection_settings_from_environment("shop", full_env(tmp_path))
    assert (settings.host, settings.port, settings.database) == (
        "127.0.0.1",
        5432,
        "shopdb",
    )
    assert settings.schema_name == "shop"


def test_the_environment_wins_over_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POSTGRES_DB", "otherdb")
    monkeypatch.setenv("POSTGRES_PORT", "6543")
    settings = connection_settings_from_environment("shop", full_env(tmp_path))
    assert (settings.database, settings.port) == ("otherdb", 6543)


def test_a_missing_key_is_named_without_any_value(tmp_path: Path) -> None:
    env = write_env(tmp_path, f"POSTGRES_DB=shopdb\nPOSTGRES_USER={SECRET_USER}\n")
    with pytest.raises(ProcessingError, match="POSTGRES_PASSWORD is not set") as raised:
        connection_settings_from_environment("shop", env)
    assert SECRET_USER not in str(raised.value), "error message must not show the user"


def test_a_non_numeric_port_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POSTGRES_PORT", "five")
    with pytest.raises(ProcessingError, match="POSTGRES_PORT must be a number"):
        connection_settings_from_environment("shop", full_env(tmp_path))


def test_no_credentials_in_the_settings_repr(tmp_path: Path) -> None:
    text = repr(connection_settings_from_environment("shop", full_env(tmp_path)))
    assert (
        SECRET_USER not in text and SECRET_PASSWORD not in text
    ), "settings repr must not show credentials"
