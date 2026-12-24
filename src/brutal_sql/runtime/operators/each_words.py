"""Read "per X" with a superlative that has no N as one row per group (ANT-123).

"earliest order per customer" asks for one order per customer. The hint
rules give "earliest" an order_limit hint with no n, and "per customer" a
modifier for top_n_per_group, window or compare_group hints only, so before
this the pipeline's only reading was ORDER BY ... LIMIT 1: the single
earliest order overall, a wrong answer.

Now:

* one_per_group_hint turns such an order_limit hint into a top_n_per_group
  hint with n = 1 (the operator's default) and the nearest "per X" word as
  its partition. Its words are both phrases, so a version that leaves
  "per customer" unused does not cover the hints;
* asks_per_group tells the ORDER BY / LIMIT operator not to apply: one
  LIMIT over all rows can never give one row per group.

An order_limit hint with its own n ("latest 2 orders per customer") is left
alone: read_hints already gives it a top_n_per_group hint with the
partition. The "per X" phrases are the hint rules' own (the modifier rules
that add to top_n_per_group), so they change with hint_rules.json.
"""

from types import MappingProxyType

from brutal_sql.runtime.hint_rules import load_hint_rules
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError

ORDER_LIMIT = "order_limit"
TOP_N_PER_GROUP = "top_n_per_group"
PARTITION_PLACEHOLDER = "word"


def each_phrases(question: str) -> list[tuple[str, MatchedWords]]:
    """Return (partition word, its phrase) for each "per X" of the question.

    "earliest order per customer" gives [("customer", "per customer")]; a
    question with no such phrase gives []. Raises OperatorError if question
    is not a string.
    """
    if not isinstance(question, str):
        raise OperatorError(f"question must be a string, got {type(question).__name__}")
    found: dict[tuple[int, int], tuple[str, MatchedWords]] = {}
    for rule in load_hint_rules():
        if not any(TOP_N_PER_GROUP in hint.adds_to for hint in rule.hints):
            continue
        for pattern in rule.patterns:
            for match in pattern.finditer(question):
                word = match.groupdict().get(PARTITION_PLACEHOLDER)
                if word:
                    words = MatchedWords(match.group(0), match.start(), match.end())
                    found[match.span()] = (word.lower(), words)
    return [found[span] for span in sorted(found)]


def has_no_row_count(hint: Hint) -> bool:
    """Return True if hint is an order_limit hint without its own n."""
    return hint.operator == ORDER_LIMIT and "n" not in hint.parameters


def asks_per_group(hint: Hint, question: str | None) -> bool:
    """Return True if an order_limit hint with no n meets a "per X" phrase.

    Such a question asks for rows per group, so no ORDER BY + LIMIT over all
    rows answers it. No question gives False.
    """
    if question is None or not has_no_row_count(hint):
        return False
    return bool(each_phrases(question))


def one_per_group_hint(question: str, hint: Hint) -> Hint | None:
    """Return the top_n_per_group hint (n = 1) an order_limit hint with no n
    and a "per X" phrase ask for, or None.

    The nearest phrase gives the partition; the hint keeps the direction,
    and its words are the order words and that phrase, in order.
    """
    if not asks_per_group(hint, question):
        return None
    start = hint.words[0].start
    partition, phrase = min(
        each_phrases(question), key=lambda found: abs(found[1].start - start)
    )
    parameters = {"direction": hint.parameters.get("direction"), "partition": partition}
    words = tuple(sorted({*hint.words, phrase}, key=lambda word: word.start))
    return Hint(
        TOP_N_PER_GROUP, MappingProxyType(parameters), words, f"{hint.rule}+each"
    )
