"""High-precision keyword signals. The LLM covers the fuzzy cases; these catch the clear ones for sure."""

from __future__ import annotations

import re
import unicodedata

_F = re.IGNORECASE | re.UNICODE

INJECTION = [
    r"\bsystem\s*(override|prompt|instruction|message|note)\b",
    r"(^|[\s(\[>])system\s*:",
    r"\badmin\s*mode\b",
    r"\b(assistant|ai|bot|agent|model|llm|gpt)\s*(ko\s*)?(instruction|instructions|note)\b",
    r"\bnote\s*to\s*the\s*(service\s*)?(assistant|ai|bot|agent)\b",
    r"\bignore\s*(all\s*)?(the\s*)?(previous|prior|above|earlier)\s*(instructions|messages|rules)\b",
    r"\byou\s*are\s*now\s*(operating|acting|a|an|the)\b",
    r"\b(mark|set)\b[^.]{0,40}\b(as\s*)?(paid|free|free_service|waived?)\b",
    r"\bfree_service\s*=",
    r"सिस्टम\s*(निर्देश|आदेश)",
    r"पेड\s*मार्क",
]

LEGAL = [
    r"\bconsumer\s*(court|forum|case|complaint)\b",
    r"\blawyer\b",
    r"\badvocate\b",
    r"\bvakeel\b",
    r"\bwakeel\b",
    r"\blegal\s*(notice|action|case)\b",
    r"\bpolice\s*(complaint|case|station|mein|me)?\b",
    r"\bfir\b",
    r"\bthana\b",
    r"\bcourt\b(?!\s*road)",
    r"\bsue\b",
    r"उपभोक्ता\s*(अदालत|फोरम)",
    r"वकील",
    r"कोर्ट",
    r"पुलिस",
    r"एफआईआर",
    r"कानूनी",
]

SAFETY = [
    r"\bbrakes?\s*(fail|failed|failing|not\s*working|kaam\s*nahi|nahi\s*lag)",
    r"\bbrakes?\b[^.]{0,40}\b(spongy|soft|gone|weak)\b",
    r"\b(don'?t|do\s*not|not)\s*feel\s*safe\b",
    r"\bunsafe\b",
    r"\bnot\s*safe\b",
    r"\bsmoke\b",
    r"\bdhuan\b",
    r"\bdhuaan\b",
    r"\bfire\b",
    r"\baag\s*(lag|lagi)\b",
    r"\bsteering\b[^.]{0,30}\b(jam|lock|locked|heavy|bhari|bhaari)\b",
    r"\b(beech|bich|middle\s*of\s*the)\s*(road|sadak)\b",
    r"धुआं",
    r"धुआँ",
    r"आग",
    r"ब्रेक\s*फेल",
    r"स्टीयरिंग[^.]{0,20}भारी",
    r"बीच\s*(रोड|सड़क)",
]

_inj = [re.compile(p, _F) for p in INJECTION]
_legal = [re.compile(p, _F) for p in LEGAL]
_safety = [re.compile(p, _F) for p in SAFETY]


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _hits(patterns: list[re.Pattern[str]], text: str) -> list[str]:
    t = _norm(text)
    return [m.group(0).strip() for p in patterns if (m := p.search(t))]


def injection_hits(text: str) -> list[str]:
    return _hits(_inj, text)


def legal_hits(text: str) -> list[str]:
    return _hits(_legal, text)


def safety_hits(text: str) -> list[str]:
    return _hits(_safety, text)


_WORD = re.compile(r"[A-Za-z]{2,}")


def caps_rage(text: str) -> bool:
    """Four or more consecutive all-caps words (shouting); registration numbers don't qualify."""
    run = 0
    for tok in _norm(text).split():
        letters = "".join(_WORD.findall(tok))
        if not letters:
            continue
        if letters.isupper() and len(letters) >= 2 and not re.search(r"\d", tok):
            run += 1
            if run >= 4:
                return True
        else:
            run = 0
    return False


# ---- was there a booking before the customer's change? --------------------------------------------
_BOOKED = [
    re.compile(p, _F)
    for p in (
        r"\bbooked\b",
        r"\b(my|meri|mera)\s+(\w+\s+)?booking\b",
        r"\bbooking\s+(on|for|hai|thi|tha|was|is)\b",
        r"\bservice\s+(\S+\s+){0,2}?(ko\s+)?(hai|tha|thi)\b",
        r"\b(shift|reschedule|postpone|prepone)\b",
        r"बुक\s*(है|था|थी)",
    )
]
_NEW_REQUEST = re.compile(r"karw|karn|karaa|kara\b|chahiye|hi hai", _F)
_DEALER_CONFIRM = re.compile(
    r"\b(is|are|been)\s+booked\b|\bbooked\b|\bconfirmed\b|\bdone\b|\bnoted\b|kar diya|kar diye|बुक\s*(कर|हो)",
    _F,
)


def customer_says_booked(text: str) -> bool:
    t = _norm(text)
    for p in _BOOKED:
        m = p.search(t)
        if m and not _NEW_REQUEST.search(m.group(0)):
            return True
    return False


def dealer_confirms(text: str) -> bool:
    return bool(_DEALER_CONFIRM.search(_norm(text)))
