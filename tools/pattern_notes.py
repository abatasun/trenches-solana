"""Pattern catalog watcher — auto-generate kartu pre-registered per BUY baru
+ isi VERDICT otomatis saat SELL muncul (bot-performance-review workflow B).

- Sumber: logs/regime_journal.csv (append-only; key = ts+token+kind)
- Kartu:  docs/pattern_notes/<YYYYMMDD>_<SYM>_<tok8>.md (template pre-registered)
- Kartu manual lama di docs/*.md otomatis TERLINK (grep alamat token), tidak diduplikat
- Verdict diisi dengan mengganti placeholder "- field: -" di bagian VERDICT
- Idempoten via logs/pattern_notes_state.json; stdout kosong = tidak ada event baru

Run: python tools/pattern_notes.py   (cron 20m, no_agent)
"""
import csv, json, os, re, time, urllib.request, urllib.parse
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOURNAL = os.path.join(ROOT, "logs", "regime_journal.csv")
STATEF = os.path.join(ROOT, "logs", "pattern_notes_state.json")
NOTEDIR = os.path.join(ROOT, "docs", "pattern_notes")
DOCS = os.path.join(ROOT, "docs")

JOURNAL_FIELDS = ["ts", "token", "symbol", "regime", "event_kind", "price", "usd",
                  "outcome_pct", "msg", "holders_delta", "lower_high_count",
                  "absorb_bars", "retrace_pct", "vol_ratio", "mcap_usd",
                  "entry_cost_pct", "exit_cost_pct", "bars_to_mfe", "mfe_pct",
                  "executor_regime", "holders_at_exit", "liq_ratio_exit", "vol_ratio_exit"]

# Katalog mulai dari era gate baru (K89 live 26/09) — BUY/SELL sebelum cutoff
# dilewati (state tetap ditandai seen biar tidak discan ulang tiap run).
CUTOFF_TS = time.mktime(time.strptime("2026-09-30", "%Y-%m-%d"))

def load_state():
    try:
        return json.load(open(STATEF, encoding="utf-8"))
    except Exception:
        return {"buys": [], "sells": [], "cards": {}}

def save_state(st):
    json.dump(st, open(STATEF, "w", encoding="utf-8"), indent=0)

def rows_journal():
    if not os.path.exists(JOURNAL):
        return []
    return list(csv.DictReader(open(JOURNAL, encoding="utf-8-sig", errors="ignore")))

def find_card(token):
    """Cari kartu existing utk token (pattern_notes dulu, lalu docs root)."""
    pref = token[:16]
    for d in (NOTEDIR, DOCS):
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            if not fn.endswith(".md"):
                continue
            try:
                txt = open(os.path.join(d, fn), encoding="utf-8", errors="ignore").read()
            except Exception:
                continue
            if pref in txt or token in txt:
                return os.path.join(d, fn)
    return None

def levels_from_msg(msg):
    """Parse level exit dari teks entry, mis. 'MICRO: ret 30% TP 40% SL -35% trail 15%'."""
    m = re.search(r"TP\s*(-?\d+(?:\.\d+)?)%\s*SL\s*(-?\d+(?:\.\d+)?)%\s*trail\s*(\d+(?:\.\d+)?)%", msg)
    if not m:
        return None
    return {"tp": float(m.group(1)), "sl": float(m.group(2)), "trail": float(m.group(3))}

def tag_from_msg(msg):
    ml = msg.lower()
    for pat, tag in [("sl live-check", "SL live"), ("trailing live-check", "trail live"),
                     ("cutloss", "cutloss"), ("timeout", "timeout"),
                     ("tp live-check", "TP live"), ("take profit", "TP"), ("tp ", "TP"),
                     ("trailing", "trail"), ("stop loss", "SL"), ("sl ", "SL")]:
        if pat in ml:
            return tag
    return "lain"

def new_card(r):
    tok = r["token"]
    sym = r.get("symbol") or ""
    if re.fullmatch(r"0x[0-9a-fA-F]+", sym):  # symbol = address terpotong
        sym = tok[2:8].upper()
    ts = datetime.fromtimestamp(int(r["ts"]))
    lv = levels_from_msg(r.get("msg", "")) or {}
    tp, sl, tr = lv.get("tp", "?"), lv.get("sl", "?"), lv.get("trail", "?")
    mcap = r.get("mcap_usd") or "-"
    return f"""# KARTU POLA — {sym} ({tok[:10]}) · {r['regime']} entry {ts.strftime('%d/%m %H:%M')} WIB

Pre-registered saat BUY (auto pattern_notes.py) — bagian prediksi JANGAN diedit setelah SELL.

## Fakta entry
- entry: ${float(r['price']):.6g} · size ${r['usd']} · mcap ${mcap}
- retrace {r.get('retrace_pct') or '-'}% · absorb {r.get('absorb_bars') or '-'} bar · Δholders {r.get('holders_delta') or '-'}
- level: TP {tp}% · SL {sl}% · trail {tr}% (dari msg entry)
- msg: {r.get('msg','')[:160]}
- link: https://dexscreener.com/robinhood/{tok}

## Prediksi pre-registered
- Jika TP/trail: setup bekerja; cek bars_to_mfe & giveback MFE→exit
- Jika SL: profil setup gagal di kondisi pasar ini; kumpulkan ≥5 sampel sebelum usul gate baru
- Jika cutloss: no follow-through setelah entry (paling murah di pasar distribusi)
- Cek dulu entry_cost+exit_cost (median C ≈ 3,9%) sebelum menyalahkan setup

## VERDICT (diisi otomatis saat SELL)
- exit_ts: -
- exit_px: -
- tag: -
- pnl_usd: -
- pnl_pct: -
- mfe_pct: -
- bars_to_mfe: -
- entry_cost_pct: -
- exit_cost_pct: -
- penjelasan: -
"""

def fill_verdict(path, r):
    txt = open(path, encoding="utf-8", errors="ignore").read()
    if "## VERDICT" not in txt:
        txt += "\n## VERDICT (diisi otomatis saat SELL)\n" + "\n".join(f"- {f}: -" for f in
            ["exit_ts","exit_px","tag","pnl_usd","pnl_pct","mfe_pct","bars_to_mfe",
             "entry_cost_pct","exit_cost_pct","penjelasan"]) + "\n"
    vals = {
        "exit_ts": datetime.fromtimestamp(int(r["ts"])).strftime("%d/%m %H:%M"),
        "exit_px": f"${float(r['price']):.6g}",
        "tag": tag_from_msg(r.get("msg", "")),
        "pnl_usd": f"${float(r['usd']):+,.2f}" if r.get("usd") else "-",
        "pnl_pct": f"{float(r['outcome_pct']):+.1f}%" if r.get("outcome_pct") else "-",
        "mfe_pct": (r.get("mfe_pct") or "-") + ("%", "")[0] if r.get("mfe_pct") else "-",
        "bars_to_mfe": r.get("bars_to_mfe") or "-",
        "entry_cost_pct": r.get("entry_cost_pct") or "-",
        "exit_cost_pct": r.get("exit_cost_pct") or "-",
        "penjelasan": (r.get("msg", "") or "-")[:200],
    }
    for k, v in vals.items():
        txt = re.sub(rf"(?m)^- {k}:.*$", f"- {k}: {v}", txt)
    open(path, "w", encoding="utf-8").write(txt)
    return vals

def tg_push(text):
    """Kirim notifikasi ke chat owner @Uusregime_bot (sendMessage, BUKAN polling —
    tidak memicu 409). Fail-safe: error tidak pernah crash watcher."""
    try:
        env_p = r"D:/regime-tg-bot/.env"
        own_p = r"D:/regime-tg-bot/state/owner_chat.txt"
        tok = chat = None
        for line in open(env_p, encoding="utf-8"):
            if line.startswith("TELEGRAM_TOKEN="):
                tok = line.split("=", 1)[1].strip()
        chat = open(own_p, encoding="utf-8").read().strip()
        if not tok or not chat:
            raise ValueError("token/owner_chat kosong")
        for i in range(0, len(text), 4000):
            body = urllib.parse.urlencode({
                "chat_id": chat,
                "text": text[i:i+4000],
                "disable_web_page_preview": "true",
            }).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage",
                                   data=body, timeout=15)
        open(os.path.join(ROOT, "logs", "pattern_notes_fail.txt"), "w").write("0")
    except Exception as e:
        fc = os.path.join(ROOT, "logs", "pattern_notes_fail.txt")
        try: n = int(open(fc).read().strip() or 0) + 1
        except Exception: n = 1
        try: open(fc, "w").write(str(n))
        except Exception: pass
        print(f"TG_PUSH_FAIL #{n}: {e}")

def main():
    st = load_state()
    os.makedirs(NOTEDIR, exist_ok=True)
    out = []
    cards = st.setdefault("cards", {})
    for r in rows_journal():
        kind, tok, key = r["event_kind"], r["token"], f"{r['ts']}_{r['token']}_{r['event_kind']}"
        if int(r["ts"]) < CUTOFF_TS:
            continue
        if kind == "BUY" and key not in st["buys"]:
            st["buys"].append(key)
            if tok not in cards or not os.path.exists(cards[tok]):
                existing = find_card(tok)
                if existing:
                    cards[tok] = existing
                    out.append(f"LINK: {tok[:10]} kartu existing -> {os.path.relpath(existing, ROOT)}")
                else:
                    ts = datetime.fromtimestamp(int(r["ts"]))
                    sym = r.get("symbol") or tok[2:8].upper()
                    if re.fullmatch(r"0x[0-9a-fA-F]+", sym):
                        sym = tok[2:8].upper()
                    p = os.path.join(NOTEDIR, f"{ts.strftime('%Y%m%d')}_{sym}_{tok[2:8]}.md")
                    open(p, "w", encoding="utf-8").write(new_card(r))
                    cards[tok] = p
                    out.append(f"KARTU BARU: {sym} {r['regime']} entry ${float(r['price']):.6g} @ {ts.strftime('%d/%m %H:%M')} -> {os.path.relpath(p, ROOT)}")
        elif kind == "SELL" and key not in st["sells"]:
            st["sells"].append(key)
            card = cards.get(tok) or find_card(tok)
            if card and os.path.exists(card):
                cards[tok] = card
                v = fill_verdict(card, r)
                out.append(f"VERDICT: {tok[:10]} tag={v['tag']} pnl={v['pnl_usd']} ({v['pnl_pct']}) -> {os.path.relpath(card, ROOT)}")
    if out:
        st["buys"], st["sells"] = st["buys"][-2000:], st["sells"][-2000:]
        save_state(st)
        tg_push("\n".join(out))
    print("\n".join(out))

if __name__ == "__main__":
    main()
