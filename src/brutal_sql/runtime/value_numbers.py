"""Find the numbers of a question: digits, decimals and words (M5.04).

    "more than 3 orders"    -> 3
    "a rating above 4.5"    -> Decimal("4.5")
    "at least twelve items" -> 12

A number must stand on its own: "3rd", "1st", "Q3", "v2", "1.2.3" and the
parts of "2024-13-45" or "10-20" are not numbers. Digits joined to other
digits by ",", ":" or "/" ("1,000", "3:30", "2024/03/01") are not read at
all, so they never give a wrong, smaller number. Negative numbers are not
read either. Only ASCII digits count. Integers are int and decimals
Decimal, never float, so a value keeps the exact digits of the question.
"""

import re
from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType

from brutal_sql.runtime.value_model import Value, ValueKind, words_of

NUMBER_WORDS: Mapping[str, int] = MappingProxyType(
    {
        word: number
        for number, word in enumerate(
            (
                "one two three four five six seven eight nine ten eleven twelve "
                "thirteen fourteen fifteen sixteen seventeen eighteen nineteen "
                "twenty"
            ).split(),
            start=1,
        )
    }
)
DIGIT_BEFORE = r"(?<![\w.-])(?<![0-9][,:/])"
DIGIT_AFTER = r"(?![\w-]|[.,:/][0-9])"
DIGITS = re.compile(DIGIT_BEFORE + r"[0-9]+(?:\.[0-9]+)?" + DIGIT_AFTER, re.ASCII)
WORDS = re.compile(
    r"(?<![\w-])(?:" + "|".join(NUMBER_WORDS) + r")(?![\w-])",
    re.IGNORECASE | re.ASCII,
)


def find_numbers(question: str) -> list[Value]:
    """Return the numbers of the question, ordered by position."""
    found = [_digit_value(question, match) for match in DIGITS.finditer(question)]
    found += [_word_value(question, match) for match in WORDS.finditer(question)]
    return sorted(found, key=lambda value: value.words.start)


def _digit_value(question: str, match: re.Match[str]) -> Value:
    """Return the value of digits: an int, or a Decimal if it has a point."""
    text = match.group(0)
    number = Decimal(text) if "." in text else int(text)
    return Value(ValueKind.NUMBER, number, words_of(question, *match.span()))


def _word_value(question: str, match: re.Match[str]) -> Value:
    """Return the value of a number word such as "three"."""
    number = NUMBER_WORDS[match.group(0).lower()]
    return Value(ValueKind.NUMBER, number, words_of(question, *match.span()))
