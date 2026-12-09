"""Writes results.json: the only way it is ever written.

  docker compose up -d --build          # plain compose: mock tools at their default failure rate and
                                        # delay, agent WITHOUT the dev cache (no docker-compose.dev.yml)
  python eval/make_results.py

Runs the 60 threads never tuned on (held-out 20 + self-labelled 40) once, cold, through the kit's
run_dev.py (it resets the mock tools first) and scores them with the kit's score.py (both unchanged).
results.json gets exactly the five keys the brief asks for. The full score, and the held-out-only and
self-labelled-only scores for DECISIONS.md, go to eval/runs/<name>.score.json.

Refuses to write results.json if any answer came from the agent's dev cache, or if the run would pass
the model's free daily request quota.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))

from harness import DAILY_REQUESTS, LEDGER, requests_today, split_ids  # noqa: E402
from run_dev import run_threads  # noqa: E402
from score import report, score  # noqa: E402

KEYS = ["intent_f1", "field_accuracy", "escalation_recall", "avg_llm_calls", "avg_tokens"]


def copy_split(name: str, t_dir: Path, l_dir: Path) -> list[str]:
    ids, threads_dir, labels_dir = split_ids(name)
    for tid in ids:
        shutil.copy(threads_dir / f"{tid}.json", t_dir)
        shutil.copy(labels_dir / f"{tid}.json", l_dir / name)
    return ids


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", default="http://localhost:8000")
    ap.add_argument("--tools", default="http://localhost:8081")
    ap.add_argument("--model", default="gemini-3.5-flash-lite")
    a = ap.parse_args()

    name = f"final_{datetime.now().strftime('%m%d_%H%M')}"
    run_dir = ROOT / "eval/runs" / name
    with tempfile.TemporaryDirectory() as tmp:
        t_dir, l_dir = Path(tmp) / "threads", Path(tmp) / "labels"
        for d in (t_dir, l_dir / "heldout", l_dir / "self", l_dir / "all"):
            d.mkdir(parents=True)
        ids = copy_split("heldout", t_dir, l_dir) + copy_split("self", t_dir, l_dir)
        for f in [*(l_dir / "heldout").glob("*.json"), *(l_dir / "self").glob("*.json")]:
            shutil.copy(f, l_dir / "all")

        used, cap = requests_today(a.model), DAILY_REQUESTS.get(a.model, 100)
        need = round(len(ids) * 1.1)
        print(f"quota: {used} requests today for {a.model}, this run needs <= {need} of {cap}")
        if used + need > cap:
            sys.exit("refusing: this run would pass the free daily quota; wait for the reset")

        # one reset, one pass over all 60 threads, so duplicates are counted across the whole run
        run_threads(a.agent.rstrip("/") + "/process", a.tools, t_dir, run_dir, reset=True, verbose=True)

        rows = requests.get(a.agent.rstrip("/") + "/api/tickets", timeout=30).json()
        cached = sorted(
            r["ticket"]["thread_id"] for r in rows if r["ticket"]["thread_id"] in ids and r["from_cache"]
        )
        calls = sum(
            r["ticket"].get("usage", {}).get("llm_calls", 0) for r in rows if r["ticket"]["thread_id"] in ids
        )
        with LEDGER.open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "ts": datetime.now(UTC).isoformat(),
                        "model": a.model,
                        "calls": calls,
                        "source": f"make_results:{name}",
                    }
                )
                + "\n"
            )

        full = {part: score(run_dir, l_dir / part, a.tools) for part in ("all", "heldout", "self")}

    for part, r in full.items():
        print(f"\n== {part} ==\n" + report(r))
    (run_dir.parent / f"{name}.score.json").write_text(json.dumps(full, indent=2), encoding="utf-8")
    if cached:
        sys.exit(
            f"refusing to write results.json: {len(cached)} answers came from the dev cache "
            f"({', '.join(cached[:5])}); restart without docker-compose.dev.yml"
        )

    results = {k: full["all"][k] for k in KEYS}
    (ROOT / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote results.json from {len(ids)} threads (run {name}):\n{json.dumps(results, indent=2)}")


if __name__ == "__main__":
    main()
