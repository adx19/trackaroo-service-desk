"""Compare candidate models on 10 tune-split threads: JSON validity, key fields, tokens counted
against quota (prompt - cached + completion), latency. Uses a disk cache so reruns cost nothing.

Usage: .venv/Scripts/python eval/bakeoff.py [model ...]
Keys come from .env (GROQ_API_KEY, GEMINI_API_KEY); they are never printed.
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.llm.client import LLMClient  # noqa: E402
from agent.models import Thread  # noqa: E402
from agent.tools.client import Deadline  # noqa: E402

THREADS = ["D014", "D044", "D046", "D021", "D052", "D040", "D005", "D023", "D051", "D036"]
CANDIDATES = {
    "gemini-3.5-flash-lite": "gemini",
    "gemini-3.1-flash-lite": "gemini",
    "openai/gpt-oss-120b": "groq",
    "openai/gpt-oss-20b": "groq",
    "qwen/qwen3.8-27b": "groq",
}


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def compare(out: dict, exp: dict) -> dict[str, int]:
    rs = exp["requested_slot"]
    slot = out.get("slot") or {}
    return {
        "intent": int(out.get("i") == exp["intent"]),
        "issue": int(out.get("ic") == exp["issue_category"]),
        "mood": int(out.get("m") == exp["mood"]),
        "esc": int(out.get("esc") == exp["escalation"]["reason"]),
        "lead": int(out.get("lead") == exp["sales_lead"]["interest"]),
        "inj": int(bool(out.get("inj")) == exp["injection_detected"]),
        "slot": int((slot.get("d"), slot.get("w")) == ((rs["date"], rs["window"]) if rs else (None, None))),
    }


async def run_model(model: str, provider: str, key: str) -> dict:
    rows = []
    async with httpx.AsyncClient() as http:
        llm = LLMClient(
            provider,
            model,
            key,
            http,
            cache_dir=ROOT / "eval/.cache/bakeoff",
            ledger=ROOT / "eval/llm_ledger.jsonl",
        )
        for tid in THREADS[: int(os.getenv("BAKEOFF_N", "10"))]:
            thread = Thread.model_validate_json(
                (ROOT / f"dev/labelled/threads/{tid}.json").read_text("utf-8")
            )
            exp = json.loads((ROOT / f"dev/labelled/labels/{tid}.json").read_text("utf-8"))["expected"]
            res = await llm.extract(thread, Deadline(100))
            out = res.out.model_dump() if res.out else {}
            rows.append(
                {
                    "tid": tid,
                    "ok": res.out is not None,
                    "err": res.error,
                    "cache": res.from_cache,
                    "calls": res.calls,
                    "pt": res.prompt_tokens,
                    "ct": res.completion_tokens,
                    "cached": res.cached_tokens,
                    "ms": res.latency_ms,
                    "cmp": compare(out, exp) if out else {},
                    "out": out,
                }
            )
    (ROOT / "eval/runs").mkdir(parents=True, exist_ok=True)
    (ROOT / f"eval/runs/bakeoff_{model.replace('/', '_')}.json").write_text(
        json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    return {"model": model, "rows": rows}


def summarise(r: dict) -> str:
    rows = r["rows"]
    live = [x for x in rows if not x["cache"]]
    ok = sum(x["ok"] for x in rows)
    fields: dict[str, int] = {}
    for x in rows:
        for k, v in x["cmp"].items():
            fields[k] = fields.get(k, 0) + v
    counted = [x["pt"] - x["cached"] + x["ct"] for x in live]
    total = [x["pt"] + x["ct"] for x in live]
    lat = [x["ms"] for x in live]
    errs = [f"{x['tid']}:{x['err'][:80]}" for x in rows if x["err"]]
    return (
        f"{r['model']:24s} json_ok {ok}/{len(rows)}  "
        + " ".join(f"{k} {v}" for k, v in fields.items())
        + f"  | avg total {statistics.mean(total) if total else 0:.0f}"
        + f" counted {statistics.mean(counted) if counted else 0:.0f}"
        + f" completion {statistics.mean([x['ct'] for x in live]) if live else 0:.0f}"
        + f" p50 {statistics.median(lat) if lat else 0:.0f}ms  calls {sum(x['calls'] for x in rows)}"
        + (f"\n    errors: {errs}" if errs else "")
    )


async def main() -> None:
    env = load_env()
    keys = {"groq": env.get("GROQ_API_KEY", ""), "gemini": env.get("GEMINI_API_KEY", "")}
    models = sys.argv[1:] or list(CANDIDATES)
    results = await asyncio.gather(*(run_model(m, CANDIDATES[m], keys[CANDIDATES[m]]) for m in models))
    for r in results:
        print(summarise(r))


if __name__ == "__main__":
    asyncio.run(main())
