"""Find the dates of a question as day ranges (M5.04).

    "on 2024-03-01"  -> [2024-03-01, 2024-03-02)
    "after March 2024" -> [2024-03-01, 2024-04-01)
    "in 2023"          -> [2023-01-01, 2024-01-01)

Only the standard library is used. An ISO date that is not a real day
("2024-02-30") is not a date. A four-digit year from 1900 to 2099 is a date
only right after a date word (in, during, after, before, since, until,
from, between), or right after another date and "and" / "to" ("between
2020 and 2023", "between March 2024 and 2025", "2024-01-01 to 2025"), so
both ends of a range are dates; anywhere else ("more than 2023 orders") it
is a number. Dates joined to digits by ",", ":" or "/" ("2024/03/01",
"2024-03-01T10:00") are not read. Only ASCII digits count. Month
abbreviations and day + month dates are not read.
"""

import calendar
import re
from datetime import date

from brutal_sql.runtime.value_model import DateRange, Value, ValueKind, words_of

MONTHS = tuple(name.lower() for name in calendar.month_name[1:])
YEAR_TEXT = r"(?:19|20)[0-9]{2}"
DIGIT_BEFORE = r"(?<![\w.-])(?<![0-9][,:/])"
DIGIT_AFTER = r"(?![\w-]|[.,:/][0-9])"
ISO_DATE = re.compile(
    DIGIT_BEFORE + r"([1-9][0-9]{3})-([0-9]{2})-([0-9]{2})" + DIGIT_AFTER, re.ASCII
)
MONTH_YEAR = re.compile(
    r"(?<!\w)(" + "|".join(MONTHS) + r")\s+(" + YEAR_TEXT + r")" + DIGIT_AFTER,
    re.IGNORECASE | re.ASCII,
)
YEAR = re.compile(DIGIT_BEFORE + r"(" + YEAR_TEXT + r")" + DIGIT_AFTER, re.ASCII)
YEAR_WORDS = frozenset("in during after before since until from between".split())
WORD_BEFORE = re.compile(r"(\w+)\s+$")
YEAR_LINK = re.compile(r"\s+(?:and|to)\s+$", re.IGNORECASE)


def find_dates(question: str) -> list[Value]:
    """Return the dates of the question as DateRange values, by position."""
    found = [
        value
        for match in ISO_DATE.finditer(question)
        if (value := _iso_value(question, match)) is not None
    ]
    found += [_month_value(question, match) for match in MONTH_YEAR.finditer(question)]
    found += _year_values(question, found)
    return sorted(found, key=lambda value: value.words.start)


def _iso_value(question: str, match: re.Match[str]) -> Value | None:
    """Return the one-day range of an ISO date, or None if it is no real day."""
    year, month, day = (int(part) for part in match.groups())
    if not 1 <= month <= 12 or not 1 <= day <= calendar.monthrange(year, month)[1]:
        return None
    first = date(year, month, day)
    following = date.fromordinal(first.toordinal() + 1)
    words = words_of(question, *match.span())
    return Value(ValueKind.DATE, DateRange(first, following), words)


def _month_value(question: str, match: re.Match[str]) -> Value:
    """Return the range of a month and year such as "March 2024"."""
    month = MONTHS.index(match.group(1).lower()) + 1
    year = int(match.group(2))
    following = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    words = words_of(question, *match.span())
    return Value(ValueKind.DATE, DateRange(date(year, month, 1), following), words)


def _year_values(question: str, dates: list[Value]) -> list[Value]:
    """Return the years that follow a date word, or a date and "and"/"to".

    dates are the dates already found (ISO and month + year).
    """
    years: list[Value] = []
    for match in YEAR.finditer(question):
        before = question[: match.start()]
        if _follows_date_word(before) or _continues_dates(before, dates + years):
            year = int(match.group(1))
            span = DateRange(date(year, 1, 1), date(year + 1, 1, 1))
            years.append(Value(ValueKind.DATE, span, words_of(question, *match.span())))
    return years


def _follows_date_word(before: str) -> bool:
    """Return True if the text before a year ends with a date word."""
    word = WORD_BEFORE.search(before)
    return bool(word and word.group(1).lower() in YEAR_WORDS)


def _continues_dates(before: str, dates: list[Value]) -> bool:
    """Return True if a year follows a date of any form and "and" or "to"."""
    link = YEAR_LINK.search(before)
    return bool(link and any(day.words.end == link.start() for day in dates))
