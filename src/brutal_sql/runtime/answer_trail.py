"""The explanation trail of a chosen version: how its SQL was reached (M5.15).

A trail reads from the retrieved candidate to the final SQL:

    base:  "customer placed orders, on ordered at." (retrieval score 0.62)
    step:  top_n_per_group from "latest 2", "per customer"
    final: "customer placed orders, on ordered at, latest 2 per customer."
           (re-scored 0.84)

not_applicable names the operators the question asked for that were tried
on this version and did not apply, so a trail never claims more than its
SQL does. The words are the question's own; no value is ever added that is
not in the question already.
"""

from dataclasses import dataclass

from brutal_sql.runtime.pipeline_model import Version


@dataclass(frozen=True)
class ScoredSentence:
    """A sentence and its cosine score against the question."""

    sentence: str
    score: float


@dataclass(frozen=True)
class TrailStep:
    """One operator of the trail and the words of the question that triggered it.

    variant tells one operator's readings apart (e.g. "max" for AGG fill);
    it is "" otherwise.
    """

    operator: str
    words: tuple[str, ...]
    variant: str = ""

    def describe(self) -> str:
        """Return the step as one line, e.g. 'top_n_per_group from "latest 2"'."""
        name = f"{self.operator}:{self.variant}" if self.variant else self.operator
        if not self.words:
            return name
        return f"{name} from " + ", ".join(f'"{words}"' for words in self.words)


@dataclass(frozen=True)
class Trail:
    """Base candidate(s) and score -> each operator and its words -> final.

    bases holds one retrieved candidate, or two for a UNION, each with its
    retrieval score; final is the version's sentence and re-scored score.
    """

    bases: tuple[ScoredSentence, ...]
    steps: tuple[TrailStep, ...]
    final: ScoredSentence
    not_applicable: tuple[str, ...] = ()

    @property
    def trigger_words(self) -> tuple[str, ...]:
        """Return every step's triggering words, in step order."""
        return tuple(words for step in self.steps for words in step.words)

    def lines(self) -> list[str]:
        """Return the trail as readable lines, base first and final last."""
        lines = [f"base: {base.sentence} ({base.score:.3f})" for base in self.bases]
        lines += [f"operator: {step.describe()}" for step in self.steps]
        if self.not_applicable:
            lines.append("asked for but not applied: " + ", ".join(self.not_applicable))
        lines.append(f"final: {self.final.sentence} ({self.final.score:.3f})")
        return lines


def build_trail(version: Version, score: float) -> Trail:
    """Return the trail of version, whose re-scored score is score.

    Raises TypeError if version is not a Version or score is not a float.
    """
    if not isinstance(version, Version) or not isinstance(score, float):
        raise TypeError("build_trail needs a Version and its float score")
    bases = tuple(
        ScoredSentence(match.candidate.sentence, match.score) for match in version.bases
    )
    steps = tuple(
        TrailStep(step.operator, step.matched_text, step.variant)
        for step in version.steps
    )
    final = ScoredSentence(version.candidate.sentence, score)
    return Trail(bases, steps, final, version.not_applicable)
