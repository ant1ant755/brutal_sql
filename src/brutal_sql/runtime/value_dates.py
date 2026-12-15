"""Find the dates of a question as day ranges (M5.04).

    "on 2024-03-01"  -> [2024-03-01, 2024-03-02)
    "after March 2024" -> [2024-03-01, 2024-04-01)
    "in 2023"          -> [2023-01-01, 2024-01-01)

Only the standard library is used. An ISO date that is not a real day
("2024-02-30") is not a date. A four-digit year from 1900 to 2099 is a date
only right after a date word (in, during, after, before, since, until,
from, between), or as the second year of "2020 and 2023" / "2020 to 2023"
whose first year is a date; anywhere else ("more than 2023 orders") it is a
number. Month abbreviations and day + month dates are not read.
"""

import calendar
import re
from datetime import date

from brutal_sql.runtime.value_model import DateRange, Value, ValueKind, words_of

MONTHS = tuple(name.lower() for name in calendar.month_name[1:])
YEAR_TEXT = r"(?:19|20)\d{2}"
ISO_DATE = re.compile(r"(?<![\w.-])([1-9]\d{3})-(\d{2})-(\d{2})(?![\w-]|\.\d)")
MONTH_YEAR = re.compile(
    r"(?<!\w)(" + "|".join(MONTHS) + r")\s+(" + YEAR_TEXT + r")(?![\w-]|\.\d)",
    re.IGNORECASE,
)
YEAR = re.compile(r"(?<![\w.-])(" + YEAR_TEXT + r")(?![\w-]|\.\d)")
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
    found += _year_values(question)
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


def _year_values(question: str) -> list[Value]:
    """Return the years of the question that follow a date word."""
    years: list[Value] = []
    for match in YEAR.finditer(question):
        before = question[: match.start()]
        if _follows_date_word(before) or _continues_years(before, years):
            year = int(match.group(1))
            span = DateRange(date(year, 1, 1), date(year + 1, 1, 1))
            years.append(Value(ValueKind.DATE, span, words_of(question, *match.span())))
    return years


def _follows_date_word(before: str) -> bool:
    """Return True if the text before a year ends with a date word."""
    word = WORD_BEFORE.search(before)
    return bool(word and word.group(1).lower() in YEAR_WORDS)


def _continues_years(before: str, years: list[Value]) -> bool:
    """Return True if a year follows a year date and "and" or "to"."""
    link = YEAR_LINK.search(before)
    return bool(link and years and years[-1].words.end == link.start())
