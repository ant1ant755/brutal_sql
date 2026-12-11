"""SQL identifier quoting and the SQL builders' error, shared by every builder."""


class SqlBuildError(ValueError):
    """Raised when a join tree cannot be turned into SQL."""


def quote_identifier(name: str) -> str:
    """Return name as a double-quoted SQL identifier, doubling inner quotes."""
    if not isinstance(name, str) or not name:
        raise SqlBuildError(f"identifier must be a non-empty string, got {name!r}")
    return '"' + name.replace('"', '""') + '"'
