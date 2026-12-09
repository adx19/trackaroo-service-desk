"""Fixed 40 tune / 20 held-out split of the labelled dev threads, stratified by intent and key tags.

Run once; the result is committed as eval/splits.json and never changed after tuning starts.
"""

import json
import random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
labels = [
    json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "dev/labelled/labels").glob("*.json"))
]


def stratum(lab: dict) -> str:
    e = lab["expected"]
    flag = ("esc" if e["escalation"]["escalate"] else "") + ("lead" if e["sales_lead"]["is_lead"] else "")
    flag += "inj" if e["injection_detected"] else ""
    return f"{e['intent']}|{flag}"


groups: dict[str, list[str]] = defaultdict(list)
for lab in labels:
    groups[stratum(lab)].append(lab["thread_id"])
rng = random.Random(20270111)
ordered: list[str] = []
for key in sorted(groups):
    ids = sorted(groups[key])
    rng.shuffle(ids)
    ordered += ids
held = sorted(ordered[1::3])  # every third thread across strata -> 20
tune = sorted(t for t in ordered if t not in held)
(ROOT / "eval/splits.json").write_text(
    json.dumps({"tune": tune, "heldout": held}, indent=1), encoding="utf-8"
)
print(len(tune), len(held))
print("heldout:", held)
