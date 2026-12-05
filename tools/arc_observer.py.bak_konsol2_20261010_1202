# -*- coding: utf-8 -*-
"""K75 — ARC Observer: deployer tracker + new-launch radar (observasi murni).
Sumber: arcscreener API publik (no auth). Tidak ada eksekusi.
Output: snapshot harian + alert TG utk token baru (<24j) & deployer berulang."""
import sys, os, json, time, urllib.request
from datetime import datetime

sys.path.insert(0, r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot/src")
ROOT = r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot"
STATE = os.path.join(ROOT, "data", "arc_observer_state.json")
API = "https://arc-api-production-ef9c.up.railway.app/api/tokens"
TG_ENV = r"C:/Users/akunp/.cursor/projects/empty-window/eth-usdc-base-bot/.env"

def tg_send(msg):
    token, chat = "", ""
    if os.path.exists(TG_ENV):
        for line in open(TG_ENV, encoding="utf-8", errors="ignore"):
            if line.startswith("TELEGRAM_BOT_TOKEN="):
                token = line.split("=", 1)[1].strip()
            elif line.startswith("TELEGRAM_CHAT_ID="):
                chat = line.split("=", 1)[1].strip()
    if not token or not chat:
        print("[TG] not configured")
        return
    try:
        import urllib.parse as up
        data = up.urlencode({"chat_id": chat, "text": msg}).encode()
        urllib.request.urlopen(urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage", data=data), timeout=10)
        print("[TG] sent")
    except Exception as e:
        print(f"[TG] fail {str(e)[:50]}")

def load_state():
    if os.path.exists(STATE):
        return json.load(open(STATE, encoding="utf-8"))
    return {"seen_tokens": [], "deployers": {}, "snapshots": []}

def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(st, open(STATE, "w", encoding="utf-8"), indent=1)

def fetch_tokens():
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(API, headers={"User-Agent": "Mozilla/5.0",
                                               "Accept": "application/json"})
    d = json.loads(urllib.request.urlopen(req, timeout=20, context=ctx).read())
    return d if isinstance(d, list) else d.get("tokens") or d.get("data") or []

def main():
    st = load_state()
    now = time.time()
    tokens = fetch_tokens()
    print(f"[ARC-OBS] fetched {len(tokens)} tokens dari arcscreener API")
    new_tokens, repeat_deployers = [], []
    for t in tokens:
        addr = (t.get("token") or "").lower()
        if not addr:
            continue
        sym = t.get("symbol") or addr[:8]
        created = t.get("created_at")
        age_h = (now*1000 - created)/3600000 if created else None
        dep = (t.get("deployer") or "").lower()
        if addr not in st["seen_tokens"]:
            st["seen_tokens"].append(addr)
            new_tokens.append((sym, addr, age_h, dep))
            # deployer tracking
            dep_d = st["deployers"].setdefault(dep, {"count": 0, "symbols": []})
            dep_d["count"] += 1
            if sym not in dep_d["symbols"]:
                dep_d["symbols"].append(sym)
            if dep_d["count"] >= 3:
                repeat_deployers.append((dep, dep_d["count"], dep_d["symbols"][-3:]))
    # alert — digest 1 pesan per run (mencegah 100 TG calls / timeout)
    new24 = [(s, a, h2, dp) for s, a, h2, dp in new_tokens
             if h2 is not None and h2 < 24][:10]
    if new24 or repeat_deployers:
        msg = "🌐 ARC DIGEST:\n"
        if new24:
            msg += f"NEW LAUNCH (<24j): {len(new24)}\n"
            for s, a, h2, dp in new24[:5]:
                msg += f"  • {s} age {h2:.0f}j dep {dp[:8]}…\n"
        for dep, cnt, syms in repeat_deployers[:3]:
            msg += f"⚠️ SERIAL DEPLOYER: {dep[:12]}… x{cnt} ({', '.join(syms)})\n"
        tg_send(msg)
    # snapshot ringkas
    st["snapshots"] = (st.get("snapshots") or [])[-30:]
    st["snapshots"].append({"ts": now, "n_tokens": len(tokens),
                            "n_new": len(new_tokens)})
    save_state(st)
    print(f"[ARC-OBS] new={len(new_tokens)} repeat_deployers={len(repeat_deployers)} "
          f"total_seen={len(st['seen_tokens'])}")

if __name__ == "__main__":
    main()
