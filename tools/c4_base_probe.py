"""[C4] Bukti offline jalur depth sisi-BASE (quote non-USDG/ETH). READ-ONLY."""
from __future__ import annotations
import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for p in (str(REPO), str(REPO / "src")):
    if p not in sys.path:
        sys.path.insert(0, p)
os.chdir(REPO)

from regime import pool_depth, rpc as rpcmod  # noqa: E402

SHADOW = REPO / "logs" / "regime_onchain_shadow.jsonl"


def last_other():
    rows = []
    with open(SHADOW, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            d = json.loads(ln)
            if d.get("quote_kind") == "other" and d.get("pool") and d.get("kind") in ("v3", "v4"):
                rows.append(d)
    return rows[-6:]


cli = rpcmod.RpcClient.from_env(timeout=12.0)
out = []
for d in last_other():
    plan = pool_depth.depth_side_plan(d.get("quote_kind"), d.get("dec_base"),
                                      d.get("px_onchain"), d.get("px_api"), d.get("anchor"))
    rec = {"token16": d.get("token16"), "kind": d.get("kind"),
           "side": plan["side"], "src": plan["src"], "dec": plan["dec"]}
    if plan["err"]:
        rec["err"] = plan["err"]
        out.append(rec)
        continue
    try:
        logs, span = pool_depth.fetch_swap_logs(cli, d["pool"], d["kind"], pin=None)
        rep = pool_depth.depth_from_logs(logs, d["kind"],
                                        bool(d.get("base_is_c0_chain")),
                                        plan["dec"], plan["unit_usd"], side=plan["side"])
        rec["n_logs"] = len(logs)
        rec["span"] = span
        rec["m2"] = {k: str(v) for k, v in (rep.get("m2") or {}).items()}
    except Exception as e:  # noqa: BLE001
        rec["err"] = f"{type(e).__name__}: {str(e)[:70]}"
    out.append(rec)

print(json.dumps(out, ensure_ascii=False)[:1200])
p = REPO / "logs" / f"c4_base_proof_{time.strftime('%Y%m%d_%H%M')}.json"
p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("proof:", p.name)
