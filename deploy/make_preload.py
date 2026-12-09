"""Write deploy/preload.json: every processed chat held by one or more running agents, for the demo queue.

    python deploy/make_preload.py http://localhost:8000 [http://localhost:8001 ...]

A thread found in several agents keeps the first agent's record.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent / "preload.json"


def get(url: str) -> object:
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def main(agents: list[str]) -> None:
    records: dict[str, dict[str, object]] = {}
    for base in agents:
        rows = get(f"{base}/api/tickets")
        assert isinstance(rows, list)
        for row in rows:
            tid = row["ticket"]["thread_id"]
            if tid in records:
                continue
            d = get(f"{base}/api/tickets/{tid}")
            assert isinstance(d, dict)
            records[tid] = {k: d[k] for k in ("thread", "ticket", "trace")} | {
                "received_at": row["received_at"]
            }
    ordered = sorted(
        records.values(), key=lambda r: str(r["received_at"])
    )  # oldest first: newest ends on top
    OUT.write_text(json.dumps(ordered, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(ordered)} chats -> {OUT}")


if __name__ == "__main__":
    main(sys.argv[1:] or ["http://localhost:8000"])
