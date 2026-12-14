"""Grounded occurrence dates and reader significance."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timezone

from filter.quality import parse_date


READER_SIGNIFICANCE = {"limited": 0.25, "useful": 0.50, "material": 0.75, "major": 0.90}

_MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August",
    "September", "October", "November", "December",
)
_FUTURE_RELEASE = re.compile(
    r"\b(?:will(?: be)?|plans? to|scheduled to|expected to)\s+"
    r"(?:launch\w*|releas\w*|introduc\w*|publish\w*|announc\w*|roll(?:ing)? out)\b"
    r"|即将(?:发布|推出|上线)|计划(?:发布|推出|上线)|将于", re.I,
)
_ANNOUNCING = re.compile(
    r"\b(?:introduc\w*|launch\w*|releas\w*|publish\w*|announc\w*|roll(?:ed|ing)? out|now available)\b"
    r"|发布|推出|上线|开放", re.I,
)
_FIRST_PERSON = re.compile(r"\b(?:we|our)\b|我们|我司|本公司", re.I)


def _source_excerpt(field, members):
    if not isinstance(field, dict):
        return None
    index = field.get("index")
    quote = field.get("quote")
    if type(index) is not int or index not in members or not isinstance(quote, str):
        return None
    quote = quote.strip()
    article = members[index]
    supplied = article.get("title", "") + " " + article.get("summary", "")[:1800]
    if not 12 <= len(quote) <= 600:
        return None
    if re.sub(r"\s+", "", quote).casefold() not in re.sub(r"\s+", "", supplied).casefold():
        return None
    return article, quote


def _quotes_date(quote: str, day: date) -> bool:
    month = _MONTHS[day.month - 1]
    month_token = rf"(?:{month}|{month[:3]}\.?)"
    day_token = rf"0?{day.day}(?:st|nd|rd|th)?"
    patterns = (
        rf"{day.year}[-/]0?{day.month}[-/]0?{day.day}",
        rf"{day.year}年\s*0?{day.month}月\s*0?{day.day}日",
        rf"{month_token}\s+{day_token},?\s+{day.year}",
        rf"{day_token}\s+{month_token},?\s+{day.year}",
    )
    return any(re.search(rf"(?<![A-Za-z0-9]){pattern}(?!\d)", quote, re.I) for pattern in patterns)


def ground_occurrence(field, members):
    """Keep an explicit date or the timestamp of a direct announcement."""
    grounded = _source_excerpt(field, members)
    if not grounded:
        return None
    article, quote = grounded
    if _FUTURE_RELEASE.search(quote):
        return None

    published = parse_date(article.get("published"))
    basis = field.get("basis")
    if basis == "explicit_date":
        try:
            day = date.fromisoformat(field.get("date", ""))
        except (TypeError, ValueError):
            return None
        if not _quotes_date(quote, day) or (published and day > published.date()):
            return None
        start = datetime.combine(day, time.min, timezone.utc)
        end = datetime.combine(day, time.max, timezone.utc)
        if published:
            end = min(end, published)
    elif basis == "announcement" and published and article.get("date_status") == "verified":
        if not _FIRST_PERSON.search(quote) or not _ANNOUNCING.search(quote):
            return None
        start = end = published
    else:
        return None

    return {"start": start.isoformat(), "end": end.isoformat(), "basis": basis,
            "url": article["url"], "quote": quote}


def occurrence_bounds(occurrence):
    if not isinstance(occurrence, dict):
        return None
    start = parse_date(occurrence.get("start"))
    end = parse_date(occurrence.get("end"))
    return (start, end) if start and end and start <= end else None


def ground_reader_significance(field, members):
    grounded = _source_excerpt(field, members)
    if not grounded:
        return None
    level, reason = field.get("level"), field.get("reason")
    if not isinstance(level, str) or level not in READER_SIGNIFICANCE or not isinstance(reason, str) or not reason.strip():
        return None
    article, quote = grounded
    return {"level": level, "reason": reason.strip()[:240], "url": article["url"], "quote": quote}
