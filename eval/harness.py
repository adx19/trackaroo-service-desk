"""Our eval harness on top of the kit's run_dev.py and score.py (both unchanged).

  python eval/harness.py --split tune            # 40 tuning threads
  python eval/harness.py --split heldout         # 20 held-out (only for the final report)
  python eval/harness.py --split self            # 40 self-labelled (only for the final report)
  python eval/harness.py --split tune --only D005,D040

Prints score.py's report, then per-field error buckets (thread, expected, got), abstain rate,
latency and usage. Refuses to start a run that would push today's LLM requests past 70% of the
model's free daily quota (days reset at midnight Pacific), unless --force.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))

from run_dev import run_threads  # noqa: E402
from score import FIELDS, _g, field_matches, report, score  # noqa: E402

LEDGER = ROOT / "eval/llm_ledger.jsonl"
DAILY_REQUESTS = {
    "gemini-3.5-flash-lite": 500,
    "gemini-3.1-flash-lite": 500,
    "openai/gpt-oss-120b": 1000,
    "openai/gpt-oss-20b": 1000,
    "qwen/qwen3.8-27b": 1000,
}
GUARD = 0.7


def pacific_day(ts: datetime) -> str:
    return (ts.astimezone(UTC) - timedelta(hours=8)).date().isoformat()


def requests_today(model: str) -> int:
    if not LEDGER.exists():
        return 0
    today = pacific_day(datetime.now(UTC))
    n = 0
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        if rec.get("model") == model and pacific_day(datetime.fromisoformat(rec["ts"])) == today:
            n += rec.get("calls", 1)
    return n


def split_ids(name: str) -> tuple[list[str], Path, Path]:
    if name == "self":
        labels = ROOT / "dev/selflabelled/labels"
        return sorted(p.stem for p in labels.glob("*.json")), ROOT / "dev/unlabelled/threads", labels
    splits = json.loads((ROOT / "eval/splits.json").read_text(encoding="utf-8"))
    ids = splits["tune"] + splits["heldout"] if name == "all" else splits[name]
    return ids, ROOT / "dev/labelled/threads", ROOT / "dev/labelled/labels"


def short(v: object) -> str:
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def buckets(outputs: Path, labels: Path, ids: list[str]) -> None:
    errs: dict[str, list[str]] = defaultdict(list)
    intent_errs, abstain, lat = [], [], []
    for tid in ids:
        rec = json.loads((outputs / f"{tid}.json").read_text(encoding="utf-8"))
        exp = json.loads((labels / f"{tid}.json").read_text(encoding="utf-8"))["expected"]
        out = rec.get("output") or {}
        lat.append(rec.get("latency_ms") or 0)
        if not out or rec.get("http_status") != 200:
            errs["ERROR"].append(f"{tid}: {rec.get('error')}")
            continue
        if out.get("needs_human"):
            abstain.append(tid)
        if out.get("intent") != exp["intent"]:
            intent_errs.append(f"{tid}: {exp['intent']} -> {out.get('intent')}")
        fm = field_matches(out, exp)
        for f in FIELDS:
            if not fm[f]:
                path = f.split(".")
                got = _g(out, *path)
                want = _g(exp, *path)
                if f in ("booking", "escalation", "sales_lead"):
                    keys = {
                        "booking": ("status", "slot_id"),
                        "escalation": ("escalate", "reason"),
                        "sales_lead": ("is_lead", "interest"),
                    }[f]
                    got = {k: (got or {}).get(k) for k in keys}
                    want = {k: (want or {}).get(k) for k in keys}
                errs[f].append(f"{tid}: want {short(want)} got {short(got)}")
    print("\nIntent errors:" + ("".join(f"\n  {e}" for e in intent_errs) or " none"))
    for f in FIELDS:
        if errs.get(f):
            print(f"\n{f} ({len(errs[f])}):" + "".join(f"\n  {e}" for e in errs[f]))
    if errs.get("ERROR"):
        print("\nERRORS:" + "".join(f"\n  {e}" for e in errs["ERROR"]))
    print(f"\nneeds_human: {len(abstain)}/{len(ids)} {abstain}")
    print(f"latency max {max(lat) if lat else 0} ms")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="tune", choices=["tune", "heldout", "self", "all"])
    ap.add_argument("--only", default="")
    ap.add_argument("--agent", default="http://localhost:8000/process")
    ap.add_argument("--tools", default="http://localhost:8081")
    ap.add_argument("--model", default="gemini-3.5-flash-lite")
    ap.add_argument("--name", default="")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    ids, threads_dir, labels_dir = split_ids(a.split)
    if a.only:
        ids = [t for t in ids if t in a.only.split(",")]
    used, cap = requests_today(a.model), DAILY_REQUESTS.get(a.model, 100)
    need = round(len(ids) * 1.1)
    print(f"quota: {used} requests today for {a.model}, this run needs <= {need}, guard {GUARD * cap:.0f}")
    if used + need > GUARD * cap and not a.force:
        sys.exit("refusing: would pass the quota guard (use --force only for the final report)")

    name = a.name or f"{a.split}_{datetime.now().strftime('%m%d_%H%M')}"
    run_dir = ROOT / "eval/runs" / name
    with tempfile.TemporaryDirectory() as tmp:
        t_dir, l_dir = Path(tmp) / "threads", Path(tmp) / "labels"
        t_dir.mkdir()
        l_dir.mkdir()
        for tid in ids:
            shutil.copy(threads_dir / f"{tid}.json", t_dir)
            shutil.copy(labels_dir / f"{tid}.json", l_dir)
        run_threads(a.agent, a.tools, t_dir, run_dir, reset=True, verbose=True)
        result = score(run_dir, l_dir, a.tools)
        calls = sum(
            (
                (json.loads((run_dir / f"{t}.json").read_text("utf-8")).get("output") or {}).get("usage")
                or {}
            ).get("llm_calls", 0)
            for t in ids
        )
        with LEDGER.open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "ts": datetime.now(UTC).isoformat(),
                        "model": a.model,
                        "calls": calls,
                        "source": f"harness:{name}",
                    }
                )
                + "\n"
            )
        print("\n" + report(result))
        buckets(run_dir, l_dir, ids)
    (run_dir.parent / f"{name}.score.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
