"""Answer a question on a schema: its best-matching candidates, best first.

answer_question is the first question -> SQL step. answer matches a question
against a PreparedSchema (see prepared_schema), so a page prepares a schema
once and answers many questions; answer_question does both in one call.
The result is an Answer, so later steps (a "cannot answer" status, ANT-75)
can add fields without changing its callers.
"""

from dataclasses import dataclass
from pathlib import Path

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.prepared_schema import (
    DEFAULT_CAPS,
    PreparedSchema,
    prepare_schema,
)
from brutal_sql.scoring import (
    DEFAULT_TOP_K,
    EmbeddingCache,
    EmbeddingError,
    Match,
    SentenceEncoder,
    check_question,
    retrieve,
)

ANSWERED = "answered"
"""Status of an Answer whose matches answer the question."""


@dataclass(frozen=True)
class Answer:
    """The result of a question: its status and its matches, best first."""

    status: str
    matches: list[Match]


def answer(prepared: PreparedSchema, question: str, k: int = DEFAULT_TOP_K) -> Answer:
    """Return the min(k, total) candidates of a prepared schema closest to question.

    Raises ProcessingError (with the cause chained) if prepared is not a
    PreparedSchema, question is not a non-blank string, k is not an integer
    of at least 1, or the question cannot be embedded or matched.
    """
    if not isinstance(prepared, PreparedSchema):
        raise ProcessingError(f"not a PreparedSchema: {type(prepared).__name__}")
    try:
        matches = retrieve(
            question,
            prepared.index,
            prepared.candidates,
            k,
            encoder=prepared.encoder,
            cache=prepared.cache,
        )
    except EmbeddingError as error:
        raise ProcessingError(
            f"cannot answer on schema {prepared.schema!r}: {error}"
        ) from error
    return Answer(ANSWERED, matches)


def answer_question(
    settings: ConnectionSettings,
    schema: str,
    question: str,
    k: int = DEFAULT_TOP_K,
    *,
    annotations_file: Path,
    work_folder: Path,
    caps: Caps = DEFAULT_CAPS,
    encoder: SentenceEncoder | None = None,
    cache: EmbeddingCache | None = None,
) -> Answer:
    """Prepare schema (see prepare_schema), then answer question on it.

    question and k are checked first, before any database work. Raises
    ProcessingError for a bad question or k, and for every error of
    prepare_schema and answer.
    """
    try:
        check_question(question, k)
    except EmbeddingError as error:
        raise ProcessingError(f"cannot answer: {error}") from error
    prepared = prepare_schema(
        settings,
        schema,
        annotations_file=annotations_file,
        work_folder=work_folder,
        caps=caps,
        encoder=encoder,
        cache=cache,
    )
    return answer(prepared, question, k)
