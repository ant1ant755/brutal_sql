"""Re-score the pipeline's versions and choose the answer (M5.15).

The operator pipeline (M5.14) turns the retrieved matches of a question into
versions, each a runnable candidate whose sentence says what its SQL does.
score_versions embeds every version's sentence with the encoder the index
was built with (through the M3.09 cache, so a sentence is embedded once) and
scores it against the question with the same cosine retrieval uses. The
best version comes first; on equal scores the version with fewer operators
wins (AGG fill not counted), then the better-ranked retrieved match, then
the order the pipeline made them in.

choose_version gives the chosen version's runnable SQL,
with every value a bound parameter (never pasted into the SQL), and its
explanation trail (answer_trail.py). Running the SQL is the read-only runner's job
(db.read_only_query).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from brutal_sql.candidates import fill_candidate
from brutal_sql.runtime.answer_trail import Trail, build_trail
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.pipeline_model import AGG_FILL, Version
from brutal_sql.runtime.value_model import Value, ValueKind
from brutal_sql.scoring import (
    EmbeddingCache,
    SentenceEncoder,
    cosine_scores,
    embed_sentences,
)
from brutal_sql.sql import FilledQuery

NEGATED_COMPARISON_RULES = ("no_more_than", "no_less_than")
"""The hint rules of a negated comparison: "no more than", "not less than"."""
EXISTS = "EXISTS ("
"""How a semi- or anti-join filter starts in a candidate's SQL."""


class AnswerError(ValueError):
    """Raised for input that cannot be re-scored or chosen from.

    No message repeats the question or a bound value.
    """


@dataclass(frozen=True)
class ScoredVersion:
    """A version and the cosine score (-1 to 1) of its sentence."""

    version: Version
    score: float

    @property
    def sentence(self) -> str:
        """Return the version's sentence: what its SQL does."""
        return self.version.candidate.sentence


@dataclass(frozen=True)
class ChosenVersion:
    """The chosen version: its score, its runnable SQL and its trail.

    query holds SQL with placeholders and the values to bind; the values
    are never written into query.sql.
    """

    version: Version
    score: float
    query: FilledQuery
    trail: Trail


def score_versions(
    question: str,
    versions: Sequence[Version],
    *,
    encoder: SentenceEncoder,
    cache: EmbeddingCache | None = None,
) -> list[ScoredVersion]:
    """Return every version with its score against question, best first.

    Equal scores: fewer operators first, then the better base rank, then
    the given order. No versions give []. Raises AnswerError if question is
    not non-blank text or versions is not a sequence of runnable Versions;
    EmbeddingError if the encoder or cache is wrong or fails.
    """
    _require_question(question)
    _require_versions(versions)
    if not versions:
        return []
    sentences = [question, *(version.candidate.sentence for version in versions)]
    vectors = embed_sentences(sentences, encoder, cache)
    scores = cosine_scores(vectors[1:], vectors[0])
    scored = [
        ScoredVersion(version, float(score)) for version, score in zip(versions, scores)
    ]
    order = sorted(range(len(scored)), key=lambda index: _rank_key(scored, index))
    return [scored[index] for index in order]


def _rank_key(scored: list[ScoredVersion], index: int) -> tuple[float, int, int, int]:
    """Sort key: higher score, fewer operators, better base rank, given order."""
    version = scored[index].version
    return (-scored[index].score, version.operator_count, version.base.rank, index)


def covers_hints(version: Version, hints: Sequence[Hint]) -> bool:
    """True when the version used every phrase the question asked an operator
    for: for each hint (AGG fill aside), every span of its words overlaps a
    span some step of the version used.

    "latest 5 orders": the order_limit step used "latest 5", which is all
    of both the order_limit and the top_n_per_group hint, so it is covered.
    "latest 2 orders per employee": an order_limit step leaves "per
    employee" of the top_n_per_group hint unused, so it is not. The hints
    are the question's own (read_hints), so a reading that applied only on
    another branch never counts. Raises AnswerError if version is not a
    Version or hints is not a sequence of Hints.
    """
    if not isinstance(version, Version):
        raise AnswerError("covers_hints needs a Version")
    if not isinstance(hints, Sequence) or not all(
        isinstance(hint, Hint) for hint in hints
    ):
        raise AnswerError("hints must be a sequence of Hint")
    used = version.used_words
    return all(
        any(_overlap(span, step) for step in used)
        for hint in hints
        if hint.operator != AGG_FILL
        for span in hint.words
    )


def covers_values(version: Version, values: Sequence[Value]) -> bool:
    """True when every number of the question is used by a step of the
    version: its words overlap words some step used (ANT-126).

    "7 orders" answered with a plain count of orders leaves 7 unused, so
    that version answers another question. Dates and enum labels are not
    checked here. Raises AnswerError if version is not a Version or values
    is not a sequence of Values.
    """
    if not isinstance(version, Version):
        raise AnswerError("covers_values needs a Version")
    if not isinstance(values, Sequence) or not all(
        isinstance(value, Value) for value in values
    ):
        raise AnswerError("values must be a sequence of Value")
    used = version.used_words
    return all(
        any(_overlap(value.words, step) for step in used)
        for value in values
        if value.kind is ValueKind.NUMBER
    )


def covers_question(
    chosen: ChosenVersion | None,
    hints: Sequence[Hint],
    values: Sequence[Value],
    *,
    exists_named: bool = False,
) -> bool:
    """True when there is a chosen version, it covers both the hints
    (covers_hints) and the numbers (covers_values) of the question, and no
    negated comparison meets an [NOT] EXISTS (negation_meets_exists).

    exists_named says the question names every [NOT] EXISTS of the version
    with its polarity ("orders with no complaints and total amount no more
    than 7", answer_exists.NAMED, ANT-127): then a negated comparison may
    meet it. None gives False. Raises AnswerError as those do, and if
    chosen is neither None nor a ChosenVersion.
    """
    if chosen is None:
        return False
    if not isinstance(chosen, ChosenVersion):
        raise AnswerError("covers_question needs a ChosenVersion or None")
    version = chosen.version
    if not exists_named and negation_meets_exists(version, hints):
        return False
    return covers_hints(version, hints) and covers_values(version, values)


def negation_meets_exists(version: Version, hints: Sequence[Hint]) -> bool:
    """True when the question asks a negated comparison ("not more than 7",
    the no_more_than / no_less_than hint rules) and the version's SQL also
    filters with an [NOT] EXISTS (ANT-126).

    Re-scoring can read "orders whose total amount is not more than 7" as
    "orders who contains order items, with total amount at most 7"; such a
    version is refused, never answered. Raises AnswerError if version is
    not a Version or hints is not a sequence of Hints.
    """
    if not isinstance(version, Version):
        raise AnswerError("negation_meets_exists needs a Version")
    if not isinstance(hints, Sequence) or not all(
        isinstance(hint, Hint) for hint in hints
    ):
        raise AnswerError("hints must be a sequence of Hint")
    negated = any(
        name in NEGATED_COMPARISON_RULES
        for hint in hints
        for name in hint.rule.split("+")
    )
    return negated and EXISTS in version.candidate.sql_template


def _overlap(first: MatchedWords, second: MatchedWords) -> bool:
    """True when two spans of the question share a character."""
    return first.start < second.end and second.start < first.end


def choose_version(scored: Sequence[ScoredVersion]) -> ChosenVersion | None:
    """Return the first (best) scored version with its SQL and trail.

    scored comes best first, as score_versions returns it; an empty list
    gives None, since there is nothing to answer with. Raises AnswerError
    if scored is not a sequence of ScoredVersions.
    """
    _require_scored(scored)
    if not scored:
        return None
    best = scored[0]
    query = final_query(best.version)
    return ChosenVersion(
        best.version, best.score, query, build_trail(best.version, best.score)
    )


def final_query(version: Version) -> FilledQuery:
    """Return the version's runnable SQL, its values as bound parameters.

    Raises AnswerError if version is not a runnable Version; SqlBuildError
    if a bound value does not fit its slot.
    """
    if not isinstance(version, Version) or not version.is_runnable:
        raise AnswerError("only a runnable Version has a final query")
    return fill_candidate(version.candidate, values=dict(version.bound_values))


def _require_scored(scored: object) -> None:
    if not isinstance(scored, Sequence) or not all(
        isinstance(item, ScoredVersion) for item in scored
    ):
        raise AnswerError("scored must be a sequence of ScoredVersion")


def _require_question(question: object) -> None:
    if not isinstance(question, str) or not question.strip():
        raise AnswerError("the question must be a non-empty string")


def _require_versions(versions: object) -> None:
    if not isinstance(versions, Sequence) or isinstance(versions, str):
        raise AnswerError("versions must be a sequence of Version")
    for version in versions:
        if not isinstance(version, Version):
            raise AnswerError(f"not a Version: {type(version).__name__}")
        if not version.is_runnable:
            raise AnswerError("every version to score must be runnable")
