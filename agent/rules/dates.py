"""Resolve date and time-window expressions (English, Hinglish, Devanagari) against a reference date.

Conventions (from the dev labels):
- plain weekday = its next occurrence after the reference date;
- "next <weekday>" / "agle hafte <weekday>" = that weekday in the following Mon-Sun week;
- several candidates: the last one wins, except one marked "nahi" / "ki jagah" / "instead of";
- a number that belongs to an address ("4th sector", "phase 2") or a time range ("6-7 baje", "shaam 5-6")
  is never a date;
- a match is strong (a weekday, aaj/kal/parso, a day with its month, "21st", "20 tareekh") or weak (a bare
  number with "ko" or "se"): callers never book from a weak match alone.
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

# Hindi number words 1 to 31 (common Latin spellings and Devanagari)
NUMBER_WORDS: dict[str, int] = {}
for day_no, spellings in enumerate(
    [
        "ek एक",
        "do दो",
        "teen tin तीन",
        "char chaar चार",
        "paanch panch पांच पाँच",
        "chhe chhah chah che छह छः छे",
        "saat sat सात",
        "aath ath आठ",
        "nau नौ",
        "das dus दस",
        "gyarah gyaarah gyara gyaara ग्यारह",
        "barah baarah bara baara बारह",
        "terah tera तेरह",
        "chaudah chaudha chodah chouda चौदह",
        "pandrah pandhrah pandra pandhra पंद्रह पन्द्रह",
        "solah sola सोलह",
        "satrah satra सत्रह",
        "atharah athara attharah atthara अठारह अट्ठारह",
        "unnis unnees unees unis उन्नीस",
        "bees bis बीस",
        "ikkees ikkis ekkees ekkis इक्कीस",
        "baais baees bais बाईस बाइस",
        "teis teyis teyees तेईस तेइस",
        "chaubis chaubees chobis chobees चौबीस",
        "pachchis pachees pacchis pachis pachhis पच्चीस",
        "chhabbis chabbis chhabees chabees छब्बीस",
        "sattais sattaees satais सत्ताईस सत्ताइस",
        "atthais athais atthaees अट्ठाईस अट्ठाइस",
        "untees untis unatees उनतीस उन्तीस",
        "tees tis तीस",
        "ikattis iktees ekattis ikatees इकतीस इकत्तीस",
    ],
    start=1,
):
    for w in spellings.split():
        NUMBER_WORDS.setdefault(w, day_no)
# number words that are also everyday words ("kar do", "tera", "sat sri akal", "bara"): a date only with
# "tareekh" or a month name next to them
AMBIGUOUS_NUMBERS = {
    "ek",
    "do",
    "tin",
    "char",
    "che",
    "sat",
    "ath",
    "nau",
    "das",
    "bara",
    "tera",
    "sola",
    "bis",
    "tis",
}
DAY_WORDS = {"tareekh", "tarikh", "तारीख"}

# a number right before these words is part of an address ("4th sector", "12th main", "3rd floor")
ADDRESS_AFTER = {
    "block",
    "blk",
    "cross",
    "main",
    "floor",
    "stage",
    "phase",
    "sector",
    "road",
    "rd",
    "street",
    "layout",
    "nagar",
    "lane",
    "colony",
    "avenue",
    "ब्लॉक",
    "ब्लाक",
    "क्रॉस",
    "मेन",
    "मंजिल",
    "स्टेज",
    "फेज",
    "फेज़",
    "सेक्टर",
    "रोड",
    "गली",
    "नगर",
    "लेआउट",
}
# ... and a number right after these ("phase 2", "sector 6", "सेक्टर 7")
ADDRESS_BEFORE = {
    "block",
    "blk",
    "stage",
    "phase",
    "sector",
    "floor",
    "lane",
    "flat",
    "house",
    "ब्लॉक",
    "ब्लाक",
    "स्टेज",
    "फेज",
    "फेज़",
    "सेक्टर",
    "मंजिल",
}
# a number right before these is a time ("6 baje", "5-6 pm")
TIME_AFTER = {"baje", "bje", "am", "pm", "बजे", "o'clock", "oclock", "min", "mins", "minute", "ghante"}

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


def _is_time(toks: list[str], i: int) -> bool:
    """The number at i is a time: before "baje"/"pm", after "shaam"/"subah", or the start of "6 se 7 baje"."""
    prev = toks[i - 1] if i else ""
    nxt = toks[i + 1] if i + 1 < len(toks) else ""
    if nxt in TIME_AFTER or prev in WINDOW_WORDS or prev in {"at", "around", "by", "between", "beech"}:
        return True
    after = toks[i + 2 : i + 4]
    return (
        nxt in {"se", "to", "-"}
        and len(after) == 2
        and (after[0].isdigit() or after[0] in NUMBER_WORDS)
        and after[1] in TIME_AFTER
    )


def _is_address(toks: list[str], i: int) -> bool:
    prev = toks[i - 1] if i else ""
    nxt = toks[i + 1] if i + 1 < len(toks) else ""
    return nxt in ADDRESS_AFTER or prev in ADDRESS_BEFORE


def resolve_date_ex(expr: str, ref: date) -> tuple[date | None, bool]:
    """The date the expression asks for, and whether it came from a strong match."""
    toks = _tokens(expr)
    # (token index, date, is_explicit_day_number, strong)
    candidates: list[tuple[int, date, bool, bool]] = []
    for i, t in enumerate(toks):
        prev = toks[i - 1] if i else ""
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        got: date | None = None
        explicit = False
        strong = True
        if t in RELATIVE:
            got = ref + timedelta(days=RELATIVE[t])
        elif t in WEEKDAYS and not (t == "sat" and nxt in {"sri", "shri", "sat"}):
            next_week = prev in NEXT_WORDS or (
                prev in {"hafte", "week", "हफ्ते"} and i >= 2 and toks[i - 2] in NEXT_WORDS
            )
            got = _weekday_date(WEEKDAYS[t], ref, next_week)
        elif (m := DAY_MONTH.match(t)) and not _is_time(toks, i) and not _is_address(toks, i):
            mon_s = m.group(2)
            month = int(mon_s) if mon_s.isdigit() else MONTHS.get(mon_s)
            if month:
                got, explicit = _month_day(int(m.group(1)), ref, month), True
                strong = not mon_s.isdigit()  # "16-jan" is strong, "16-1" could be anything
        elif t in NUMBER_WORDS and not _is_time(toks, i) and not _is_address(toks, i):
            month = MONTHS.get(nxt) or MONTHS.get(prev)
            strong = nxt in DAY_WORDS or month is not None
            if strong or (nxt in {"ko", "को", "se"} and t not in AMBIGUOUS_NUMBERS):
                got, explicit = _month_day(NUMBER_WORDS[t], ref, month), True
        elif (m := ORDINAL.match(t)) and not _is_time(toks, i) and not _is_address(toks, i):
            day = int(m.group(1))
            month = MONTHS.get(nxt) or MONTHS.get(prev)
            strong = bool(m.group(2)) or nxt in DAY_WORDS or month is not None
            is_day = strong or nxt in {"ko", "को", "se"}
            if nxt in {"km", "k", "lakh"}:
                is_day = False
            if is_day:
                got, explicit = _month_day(day, ref, month), True
        if got is not None:
            candidates.append((i, got, explicit, strong))

    live = [c for c in candidates if not _negated(toks, c[0])]
    if not live:
        return None, False
    last_i, last, _, last_strong = live[-1]
    # "Monday 18th" / "Wednesday 20th": an explicit day number next to a weekday wins
    for i, d, explicit, strong in live:
        if explicit and abs(i - last_i) <= 2 and i != last_i:
            return d, strong or last_strong
    return last, last_strong


def resolve_date(expr: str, ref: date) -> date | None:
    return resolve_date_ex(expr, ref)[0]


def names_day(expr: str, d: date) -> bool:
    """The phrase names day d: its day number (not a time or an address) or its weekday."""
    toks = _tokens(expr)
    for i, t in enumerate(toks):
        if WEEKDAYS.get(t) == d.weekday():
            return True
        if _is_time(toks, i) or _is_address(toks, i):
            continue
        m = ORDINAL.match(t)
        if m and int(m.group(1)) == d.day:
            return True
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if NUMBER_WORDS.get(t) == d.day and (t not in AMBIGUOUS_NUMBERS or nxt in DAY_WORDS):
            return True
    return False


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
    hours: list[tuple[int, str, bool]] = []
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
            hours.append((m.start(), w, suffix in {"am", "pm"}))
    # "shaam 7 baje": a window word decides; a bare hour counts only without one, am/pm always
    found += [(i, w) for i, w, ampm in hours if ampm or not found]
    if not found:
        return None
    return sorted(found)[-1][1]


def in_service_range(d: date) -> bool:
    return FIRST_SLOT <= d <= LAST_SLOT and d.weekday() != 6
