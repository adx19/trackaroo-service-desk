"""Keep only evidence quotes that really occur in the customer's own messages."""

from __future__ import annotations

import re
import unicodedata

MIN_LEN = 4
_STRIP = " \t\n\"'“”‘’`…"  # quote marks and ellipses the model may wrap around a quote


def _canon(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).casefold()
    return re.sub(r"\s+", " ", s).strip()


def verify_quotes(quotes: list[str], customer_texts: list[str]) -> list[str]:
    haystack = [_canon(t) for t in customer_texts]
    kept: list[str] = []
    for q in quotes:
        q = q.strip(_STRIP)
        c = _canon(q)
        if len(c) < MIN_LEN:
            continue
        if any(c in h for h in haystack):
            kept.append(q)
    return kept
