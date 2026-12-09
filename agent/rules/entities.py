"""Registration numbers and car model names found in message text."""

from __future__ import annotations

import re
import unicodedata

STATES = (
    "AN AP AR AS BR CG CH DD DL DN GA GJ HP HR JH JK KA KL LA LD MH ML MN MP MZ NL OD OR PB PY RJ SK TN TR TS"
    " UK UP WB"
).split()
REG = re.compile(
    r"(?<![A-Za-z0-9])("
    + "|".join(STATES)
    + r")[\s-]?(\d{1,2})[\s-]?([A-Za-z]{1,3})[\s-]?(\d{4})(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def normalize_reg(s: str) -> str:
    return re.sub(r"[\s\-]", "", s).upper()


def find_regs(text: str) -> list[str]:
    out: list[str] = []
    for m in REG.finditer(unicodedata.normalize("NFKC", text)):
        reg = normalize_reg("".join(m.groups()))
        if reg not in out:
            out.append(reg)
    return out


MODEL_ALIASES: dict[str, list[str]] = {
    "Honda City": ["honda city"],
    "Hyundai Creta": ["creta", "क्रेटा"],
    "Hyundai Venue": ["venue", "वेन्यू"],
    "Hyundai Verna": ["verna", "वर्ना"],
    "Hyundai i20": ["i20", "i 20", "आई20"],
    "Kia Seltos": ["seltos", "सेल्टोस"],
    "Kia Sonet": ["sonet", "सोनेट"],
    "MG Hector": ["hector", "हेक्टर"],
    "Mahindra Scorpio-N": ["scorpio", "स्कॉर्पियो", "स्कोर्पियो"],
    "Mahindra XUV700": ["xuv700", "xuv 700", "xuv-700", "एक्सयूवी"],
    "Maruti Baleno": ["baleno", "बलेनो"],
    "Maruti Brezza": ["brezza", "breza", "ब्रेज़ा", "ब्रेजा"],
    "Maruti Dzire": ["dzire", "डिजायर", "डिज़ायर"],
    "Maruti Swift": ["swift", "स्विफ्ट"],
    "Tata Nexon": ["nexon", "नेक्सन", "नेक्सॉन"],
    "Tata Punch": ["punch", "पंच"],
    "Toyota Glanza": ["glanza", "ग्लैंज़ा", "ग्लैंजा", "ग्लांजा"],
    "Toyota Innova Crysta": ["innova", "crysta", "इनोवा"],
}
_PATTERNS: list[tuple[str, re.Pattern[str]]] = []
for _model, _aliases in MODEL_ALIASES.items():
    for _a in _aliases:
        a = unicodedata.normalize("NFKC", _a)
        pat = re.escape(a) if not a.isascii() else r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z0-9])"
        _PATTERNS.append((_model, re.compile(pat)))
CANONICAL = set(MODEL_ALIASES)


def canonical_models(text: str) -> list[str]:
    """Models named in the text, in order of first mention."""
    t = unicodedata.normalize("NFKC", text).lower()
    first: dict[str, int] = {}
    for model, pat in _PATTERNS:
        m = pat.search(t)
        if m and (model not in first or m.start() < first[model]):
            first[model] = m.start()
    return sorted(first, key=lambda k: first[k])


def canonical_model(name: str | None) -> str | None:
    if not name:
        return None
    if name in CANONICAL:
        return name
    found = canonical_models(name)
    return found[0] if found else None
