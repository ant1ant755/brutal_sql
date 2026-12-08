"""Find candidates the scorer cannot tell apart: one sentence, different SQL.

The scorer only sees sentences. If two candidates read the same but stand
for different SQL, one of them can never win: that is a *sentence
collision*, and the template or annotation that makes it should be fixed.
Candidates with the same sentence **and** the same SQL (e.g. one tree read
from two roots) are *duplicates*: they are dropped, keeping the first, and
only counted.

Sentences are compared exactly, as written. Nothing here depends on how a
candidate was built, so any list of Candidate records can be checked (plain,
aggregation, or the derived-node candidates of M4).
"""

from collections.abc import Iterable
from typing import NamedTuple

from brutal_sql.candidates.model import Candidate, CandidateError

DEFAULT_EXAMPLES = 3
"""How many collisions describe_check shows by default."""


class SentenceCollision(NamedTuple):
    """One sentence that stands for two or more different SQL templates.

    candidates holds the first candidate of each distinct SQL, in input order.
    """

    sentence: str
    candidates: tuple[Candidate, ...]


class CandidateCheck(NamedTuple):
    """The result of check_candidates.

    candidates are the input without duplicates, in input order.
    duplicates_dropped counts the candidates removed as duplicates.
    collisions lists each colliding sentence once, in first-seen order.
    """

    candidates: list[Candidate]
    duplicates_dropped: int
    collisions: tuple[SentenceCollision, ...]

    @property
    def collision_count(self) -> int:
        """The number of sentences that stand for more than one SQL."""
        return len(self.collisions)


def drop_duplicate_candidates(
    candidates: Iterable[Candidate],
) -> tuple[list[Candidate], int]:
    """Return the candidates without repeats of a (sentence, SQL) pair, and a count.

    The first candidate of each pair is kept; order is kept. Raises
    CandidateError if candidates is not iterable or holds a non-Candidate.
    """
    kept: dict[tuple[str, str], Candidate] = {}
    checked = _require_candidates(candidates)
    for candidate in checked:
        kept.setdefault((candidate.sentence, candidate.sql_template), candidate)
    return list(kept.values()), len(checked) - len(kept)


def find_sentence_collisions(
    candidates: Iterable[Candidate],
) -> tuple[SentenceCollision, ...]:
    """Return each sentence that stands for more than one distinct SQL template.

    Duplicates (same sentence and SQL) are not collisions: a collision lists
    the first candidate of each distinct SQL. Raises CandidateError if
    candidates is not iterable or holds a non-Candidate.
    """
    by_sentence: dict[str, dict[str, Candidate]] = {}
    for candidate in _require_candidates(candidates):
        templates = by_sentence.setdefault(candidate.sentence, {})
        templates.setdefault(candidate.sql_template, candidate)
    return tuple(
        SentenceCollision(sentence, tuple(templates.values()))
        for sentence, templates in by_sentence.items()
        if len(templates) > 1
    )


def check_candidates(candidates: Iterable[Candidate]) -> CandidateCheck:
    """Drop duplicate candidates, then find the sentence collisions left.

    Raises CandidateError if candidates is not iterable or holds a
    non-Candidate.
    """
    kept, dropped = drop_duplicate_candidates(candidates)
    return CandidateCheck(kept, dropped, find_sentence_collisions(kept))


def describe_check(check: CandidateCheck, examples: int = DEFAULT_EXAMPLES) -> str:
    """Return the check as text: counts, then up to `examples` collisions.

    Each collision shows its sentence and the ids of its candidates. Raises
    CandidateError if check is not a CandidateCheck or examples is not an
    integer of at least 0.
    """
    if not isinstance(check, CandidateCheck):
        raise CandidateError(f"not a CandidateCheck: {check!r}")
    if type(examples) is not int or examples < 0:
        raise CandidateError(f"examples must be an integer >= 0, got {examples!r}")
    lines = [
        f"{len(check.candidates)} candidates, {check.duplicates_dropped} "
        f"duplicates dropped, {check.collision_count} sentence collisions"
    ]
    for collision in check.collisions[:examples]:
        ids = ", ".join(candidate.candidate_id for candidate in collision.candidates)
        lines.append(f"  collision: {collision.sentence!r} -> {ids}")
    hidden = check.collision_count - min(examples, check.collision_count)
    if hidden:
        lines.append(f"  ... and {hidden} more")
    return "\n".join(lines)


def _require_candidates(candidates: Iterable[Candidate]) -> list[Candidate]:
    """Return candidates as a list; raise CandidateError for bad input."""
    if isinstance(candidates, (str, bytes)) or not isinstance(candidates, Iterable):
        raise CandidateError(f"candidates must be an iterable, got {candidates!r}")
    listed = list(candidates)
    wrong = [item for item in listed if not isinstance(item, Candidate)]
    if wrong:
        raise CandidateError(f"not a Candidate: {wrong[0]!r}")
    return listed
