"""The Answer of a question and its statuses (answer_question re-exports them).

An Answer is "answered" when a candidate fits the question, "cannot_answer"
when none does (never a guess), and "answered_by_fallback" when no
candidate fits but the Fallback (flow/fallback.py) gave an answer. A
cannot_answer Answer from the operators carries its closest versions as
hints and a short reason (M5.16).
"""

from dataclasses import dataclass

from brutal_sql.flow.fallback import FallbackAnswer
from brutal_sql.runtime.answer import ChosenVersion, ScoredVersion
from brutal_sql.runtime.answer_hints import ClosestMatch
from brutal_sql.scoring import Match

ANSWERED = "answered"
"""Status of an Answer whose matches answer the question."""

CANNOT_ANSWER = "cannot_answer"
"""Status of an Answer whose best score is below min_score: no candidate fits."""

ANSWERED_BY_FALLBACK = "answered_by_fallback"
"""Status of an Answer no candidate fits, answered by the Fallback instead."""


@dataclass(frozen=True)
class Answer:
    """The result of a question: its status and its matches, best first.

    After the operators run (answer_with_operators), chosen is the best
    re-scored version (its SQL and trail) and versions every scored
    version, best first; answer alone leaves them empty. A refused Answer
    has no chosen version; hints holds its closest versions (sentence,
    score and trail, no SQL) and reason says why it was refused. fallback
    is the Fallback's answer when the status is ANSWERED_BY_FALLBACK.
    """

    status: str
    matches: list[Match]
    chosen: ChosenVersion | None = None
    versions: tuple[ScoredVersion, ...] = ()
    hints: tuple[ClosestMatch, ...] = ()
    reason: str = ""
    fallback: FallbackAnswer | None = None

    @property
    def best_score(self) -> float | None:
        """The score of the first match, or None if there are no matches."""
        return self.matches[0].score if self.matches else None

    @property
    def final_score(self) -> float | None:
        """The re-scored score of the chosen version, or None without one."""
        return self.chosen.score if self.chosen else None

    @property
    def from_fallback(self) -> bool:
        """True when the answer came from the Fallback, not the operators."""
        return self.fallback is not None
