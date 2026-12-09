"""Resolve date and time-window expressions (English, Hinglish, Devanagari) against a reference date.

Conventions (from the dev labels):
- plain weekday = its next occurrence after the reference date;
- "next <weekday>" / "agle hafte <weekday>" = that weekday in the following Mon-Sun week;
- several candidates: the last one wins, except one marked "nahi" / "ki jagah" / "instead of".
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

FIRST_SLOT, LAST_SLOT = date(2027, 1, 12), date(2027, 2, 6)

WEEKDAYS: dict[str, int] = {}
for i, names in enumerate(
    [
        "monday mon somvar somwar सोमवार",
        "tuesday tue tues mangalvar mangalwar मंगलवार",
        "wednesday wed budhvar budhwar बुधवार",
        "thursday thu thur thurs guruvar guruwar brihaspativar गुरुवार",
        "friday fri shukravar shukrawar शुक्रवार",
        "saturday sat shanivar shaniwar शनिवार",
        "sunday ravivar raviwar itwar itvaar रविवार इतवार",
    ]
):
    for n in names.split():
        WEEKDAYS[n] = i

RELATIVE = {
    "aaj": 0,
    "aj": 0,
    "today": 0,
    "आज": 0,
    "kal": 1,
    "kl": 1,
    "tomorrow": 1,
    "tmrw": 1,
    "tmr": 1,
    "tomorow": 1,
    "कल": 1,
    "parso": 2,
    "parson": 2,
    "parsoon": 2,
    "परसों": 2,
    "परसो": 2,
}
MONTHS = {"jan": 1, "january": 1, "feb": 2, "february": 2, "जनवरी": 1, "फरवरी": 2}
NEGATORS_AFTER = {"nahi", "nahin", "nai", "not", "cancel", "नहीं"}
NEGATORS_BEFORE = {"instead", "except"}  # "instead of tuesday"
NEXT_WORDS = {"next", "agle", "agla", "agli", "अगले"}

# split on spaces and punctuation only: \w would cut Devanagari words at their vowel signs
TOKEN = re.compile(r"[^\s.,!?;:()\[\]{}\"'“”‘’…|<>*~]+")
ORDINAL = re.compile(r"^(\d{1,2})(st|nd|rd|th)?$")
DAY_MONTH = re.compile(r"^(\d{1,2})[-/]([a-z]+|\d{1,2})$")


def _tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).lower()
    return TOKEN.findall(text)


def _negated(tokens: list[str], i: int) -> bool:
    after = tokens[i + 1 : i + 3]
    if any(t in NEGATORS_AFTER for t in after[:1]):
        return True
    if after[:2] == ["ki", "jagah"] or after[:2] == ["ke", "bajaye"] or after[:2] == ["ke", "badle"]:
        return True
    before = tokens[max(0, i - 2) : i]
    if any(t in NEGATORS_BEFORE for t in before):
        return True
    # "19 se 26": the date before "se" is the old one
    return after[:1] == ["se"]


def _month_day(day: int, ref: date, month: int | None = None) -> date | None:
    if not 1 <= day <= 31:
        return None
    if month is None:
        month = ref.month if day >= ref.day else ref.month % 12 + 1
    year = ref.year + (1 if month < ref.month else 0)
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _weekday_date(wd: int, ref: date, next_week: bool) -> date:
    if next_week:
        next_monday = ref + timedelta(days=7 - ref.weekday())
        return next_monday + timedelta(days=wd)
    delta = (wd - ref.weekday()) % 7 or 7
    return ref + timedelta(days=delta)


def resolve_date(expr: str, ref: date) -> date | None:
    toks = _tokens(expr)
    candidates: list[tuple[int, date, bool]] = []  # (token index, date, is_explicit_day_number)
    for i, t in enumerate(toks):
        prev = toks[i - 1] if i else ""
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        got: date | None = None
        explicit = False
        if t in RELATIVE:
            got = ref + timedelta(days=RELATIVE[t])
        elif t in WEEKDAYS and not (t == "sat" and nxt in {"sri", "shri", "sat"}):
            next_week = prev in NEXT_WORDS or (
                prev in {"hafte", "week", "हफ्ते"} and i >= 2 and toks[i - 2] in NEXT_WORDS
            )
            got = _weekday_date(WEEKDAYS[t], ref, next_week)
        elif m := DAY_MONTH.match(t):
            mon_s = m.group(2)
            month = int(mon_s) if mon_s.isdigit() else MONTHS.get(mon_s)
            if month:
                got, explicit = _month_day(int(m.group(1)), ref, month), True
        elif m := ORDINAL.match(t):
            day = int(m.group(1))
            is_day = (
                bool(m.group(2))
                or nxt
                in {"tareekh", "tarikh", "तारीख", "ko", "को", "jan", "january", "feb", "february", "se"}
                or prev in MONTHS
            )
            if nxt in {"baje", "am", "pm", "बजे", "min", "mins", "minute", "ghante", "km", "k", "lakh"}:
                is_day = False
            if is_day:
                month = MONTHS.get(nxt) or MONTHS.get(prev)
                got, explicit = _month_day(day, ref, month), True
        if got is not None:
            candidates.append((i, got, explicit))

    live = [c for c in candidates if not _negated(toks, c[0])]
    if not live:
        return None
    last_i, last, _ = live[-1]
    # "Monday 18th" / "Wednesday 20th": an explicit day number next to a weekday wins
    for i, d, explicit in live:
        if explicit and abs(i - last_i) <= 2 and i != last_i:
            return d
    return last


WINDOW_WORDS = {
    "morning": "morning",
    "subah": "morning",
    "suba": "morning",
    "सुबह": "morning",
    "savere": "morning",
    "afternoon": "afternoon",
    "dopahar": "afternoon",
    "dopehar": "afternoon",
    "dophar": "afternoon",
    "दोपहर": "afternoon",
    "lunch": "afternoon",
    "noon": "afternoon",
    "evening": "evening",
    "shaam": "evening",
    "sham": "evening",
    "shām": "evening",
    "शाम": "evening",
}
HOUR = re.compile(r"(?<![\d:.])(\d{1,2})(?::\d{2})?\s*(am|pm|baje|बजे|o'?clock)?(?![a-z\d.])", re.IGNORECASE)


def _hour_window(h: int, suffix: str) -> str | None:
    if suffix == "pm" and h < 12:
        h += 12
    elif suffix == "am":
        pass
    elif h <= 6:  # "2 baje", "around 2", "after 5": afternoon/evening hours
        h += 12
    if 6 <= h < 12:
        return "morning"
    if 12 <= h < 16:
        return "afternoon"
    if 16 <= h <= 21:
        return "evening"
    return None


def resolve_window(expr: str) -> str | None:
    text = unicodedata.normalize("NFKC", expr).lower()
    found: list[tuple[int, str]] = []
    for t in TOKEN.finditer(text):
        w = WINDOW_WORDS.get(t.group())
        if w:
            found.append((t.start(), w))
    for m in HOUR.finditer(text):
        suffix = (m.group(2) or "").lower()
        before = text[max(0, m.start() - 8) : m.start()]
        if not suffix and not re.search(r"(around|after|by|at|till|before)\s*$", before):
            continue  # a bare number is a date, not a time
        w = _hour_window(int(m.group(1)), suffix.replace("बजे", "baje"))
        if w:
            found.append((m.start(), w))
    if not found:
        return None
    return sorted(found)[-1][1]


def in_service_range(d: date) -> bool:
    return FIRST_SLOT <= d <= LAST_SLOT and d.weekday() != 6
