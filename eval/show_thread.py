"""Print threads compactly with the customer records their phones/regs point to (for hand labelling).

python eval/show_thread.py dev/unlabelled/threads D061 D062 ...
"""

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.rules.entities import find_regs  # noqa: E402

customers = json.loads((ROOT / "mock-tools/data/customers.json").read_text("utf-8"))
slots = {
    (s["date"], s["window"]): s for s in json.loads((ROOT / "mock-tools/data/slots.json").read_text("utf-8"))
}
full = sorted(f"{d[5:]}{w[0].upper()}" for (d, w), s in slots.items() if s["booked"] >= s["capacity"])
print("FULL slots:", " ".join(full))
folder = ROOT / sys.argv[1]
for tid in sys.argv[2:]:
    t = json.loads((folder / f"{tid}.json").read_text("utf-8"))
    now = datetime.fromisoformat(t["now"])
    print(f"\n## {tid} now {now:%a %Y-%m-%d %H:%M}")
    for m in t["messages"]:
        ts = datetime.fromisoformat(m["ts"])
        print(
            f"  {m['id']} {m['sender'][0].upper()} {m['channel'][:2]} {m['phone'][-4:]} {ts:%a %d %H:%M} {m['type'][:5]}: {m['text']}"
        )
    phones = {m["phone"] for m in t["messages"]}
    regs = {r for m in t["messages"] for r in find_regs(m["text"])}
    for c in customers:
        hit = phones & set(c["phones"]) or regs & {v["reg_number"] for v in c["vehicles"]}
        if hit:
            vs = "; ".join(
                f"{v['model']} {v['reg_number']} ins {v['insurance_expiry']}"
                + (
                    f" job {v['open_job']['status']} {v['open_job']['estimate_inr']}"
                    if v.get("open_job")
                    else ""
                )
                for v in c["vehicles"]
            )
            print(
                f"  DB {c['customer_id']} {c['name']} via {sorted(hit)} | {vs} | pending {c.get('pending_payment_inr', 0)}"
            )
