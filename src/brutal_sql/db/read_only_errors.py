"""Errors of the read-only runner; messages name no credentials or values."""

from brutal_sql.errors import ProcessingError


class ReadOnlyQueryError(ProcessingError):
    """A read-only statement failed; the message names no credentials."""


class ReadOnlyViolationError(ReadOnlyQueryError):
    """The statement tried to change data, or was refused as not read only."""


class RefusedStatementError(ReadOnlyViolationError):
    """The statement is not one plain read, so it was never sent."""


class QueryTimeoutError(ReadOnlyQueryError):
    """The statement ran past the statement timeout and was stopped."""


class ReadOnlyUserError(ProcessingError):
    """The read-only user could not be set up or is not least-privilege."""
