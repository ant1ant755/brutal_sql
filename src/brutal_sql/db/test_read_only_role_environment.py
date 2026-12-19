"""Tests for the optional BRUTAL_SQL_READ_ONLY_ROLE setting (ANT-106 review)."""

from pathlib import Path

import pytest

from brutal_sql.db.environment import (
    READ_ONLY_ROLE_KEY,
    read_only_role_from_environment,
)


@pytest.fixture(autouse=True)
def no_role_in_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(READ_ONLY_ROLE_KEY, raising=False)


def test_unset_role_is_none(tmp_path: Path) -> None:
    assert read_only_role_from_environment(tmp_path / "missing.env") is None


def test_role_is_read_from_the_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"{READ_ONLY_ROLE_KEY}=reader\n")
    assert read_only_role_from_environment(env_file) == "reader"


def test_the_environment_wins_over_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"{READ_ONLY_ROLE_KEY}=from_file\n")
    monkeypatch.setenv(READ_ONLY_ROLE_KEY, "from_environment")
    assert read_only_role_from_environment(env_file) == "from_environment"


def test_a_blank_role_is_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(READ_ONLY_ROLE_KEY, "   ")
    assert read_only_role_from_environment(tmp_path / "missing.env") is None


def test_env_example_documents_the_role_without_a_value() -> None:
    example = Path(__file__).resolve().parents[3] / ".env.example"
    lines = example.read_text().splitlines()
    (documented,) = [line for line in lines if READ_ONLY_ROLE_KEY in line]
    assert documented.startswith("#"), "the role is optional, so it is commented"
