"""Generate dashboard HTML posisi Regime Engine (open + closed, harga realtime).

Data source: logs/regime_state/*.json (open) + logs/regime_journal.csv (closed).
Harga live di-fetch browser via DexScreener API (publik, refresh 60s).
Output: logs/regime_dashboard.html — buka di browser.
"""
import csv
import glob
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from regime.state import load_token_state

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "logs" / "regime_state"
JOURNAL = ROOT / "logs" / "regime_journal.csv"
OUT = ROOT / "logs" / "regime_dashboard.html"

sys.path.insert(0, str(ROOT / "tools"))
from journal_sidecar import load_corrections, usd_real            # noqa: E402
_CORR = load_corrections()                       # KOREKSI 09/10: sidecar otoritatif


def collect():
    open_pos, closed = [], []
    # K25 fix: journal BUY terakhir per token (full & truncated) — sumber Age
    # akurat (sp.ts = open-time bar 4h, meleset 3-4j dari BUY sebenarnya).
    buy_ts_by_tok = {}
    if JOURNAL.exists():
        with open(JOURNAL, encoding="utf-8-sig", errors="ignore") as f:
            for r in csv.DictReader(f):
                if r.get("event_kind") == "BUY" and r.get("token") and r.get("ts"):
                    t16 = r["token"].lower()
                    try:
                        ts = int(r["ts"])
                    except ValueError:
                        continue
                    if ts > buy_ts_by_tok.get(t16, 0):
                        buy_ts_by_tok[t16] = ts
    for f in glob.glob(str(STATE_DIR / "*.json")):
        try:
            st = load_token_state(f.replace(".json", ""))
        except Exception:
            continue
        if st is None or not getattr(st, "strategy_pos", None):
            continue
        sp = st.strategy_pos
        px = st.bars_4h[-1][4] if st.bars_4h else None
        tok_l = st.token.lower()
        # Age akurat: BUY terakhir di journal; fallback bar-open ts
        opened_ts = buy_ts_by_tok.get(tok_l) or buy_ts_by_tok.get(tok_l[:16]) or sp.get("ts", 0)
        open_pos.append({
            "token": st.token, "symbol": st.symbol or st.token[:8],
            "pool": st.pool_address, "regime": st.strategy_regime,
            "entry": sp["price"], "last_bar": px,
            "bar_ts": (st.bars_4h[-1][0] if st.bars_4h else 0),
            "sl": sp["sl_px"], "trail_pct": (sp.get("trail_pct") or 0) * 100,
            "trail_peak": sp.get("trail_peak") or sp["price"],
            "max_bars": sp.get("max_bars", 42), "bars": sp.get("bars", 0),
            "opened_ts": opened_ts,
        })
    if JOURNAL.exists():
        with open(JOURNAL, encoding="utf-8-sig", errors="ignore") as f:
            rows = list(csv.DictReader(f))
        by_tok = {}
        for r in rows:
            if not r.get("token") or not r.get("ts") or not r.get("event_kind"):
                continue  # baris parsial (file ditulis engine saat dibaca)
            by_tok.setdefault(r["token"], []).append(r)
        # resolve truncated token (16-char) → full address via state files
        full_map = {}
        for f2 in glob.glob(str(STATE_DIR / "*.json")):
            full_map.setdefault(os.path.basename(f2)[:-5].lower(), os.path.basename(f2)[:-5])
        def _resolve(tok):
            tok_l = tok.lower()
            if len(tok_l) == 40:
                return tok_l
            for k, v in full_map.items():
                if k.startswith(tok_l):
                    return v
            return tok
        for tok, evs in by_tok.items():
            tok_full = _resolve(tok)
            buys = sorted([e for e in evs if e["event_kind"] == "BUY"], key=lambda x: int(x["ts"]))
            sells = sorted([e for e in evs if e["event_kind"] == "SELL"], key=lambda x: int(x["ts"]))
            for s in sells:
                if not s.get("outcome_pct") or not s.get("price"):
                    continue  # baris void/contaminated (tanpa outcome valid)
                prior = [b for b in buys if int(b["ts"]) < int(s["ts"])]
                if prior:
                    b = prior[-1]
                    closed.append({
                        "token": tok_full, "symbol": s["symbol"], "regime": s["regime"],
                        "entry": float(b["price"]), "exit": float(s["price"]),
                        # K54c: usd konsisten = capital($1000)×outcome% — kolom usd legacy tak konsisten
                        # K79 koreksi 17/09: pnl_usd = kolom 'usd' journal (PnL signed asli).
                        # Dulu: 10.0×outcome_pct (asumsi modal $1000) — inflasi ~100x krn 'usd'
                        # pada SELL = PnL signed, bukan modal. Verifikasi: implied capital median $1000.
                        "outcome_pct": float(s["outcome_pct"]),
                        # KOREKSI 09/10: kolom usd bisa phantom (unit feed) -> sidecar otoritatif
                        "pnl_usd": round(usd_real(_CORR, int(s["ts"]), tok_full,
                                                  float(s.get("usd") or 0.0)), 2),
                        "pnl_written": round(float(s.get("usd") or 0.0), 2),
                        "exit_msg": s["msg"], "ts_exit": int(s["ts"]),
                    })
    return open_pos, closed


HTML = """<!doctype html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Regime Engine — Position Terminal</title>
<style>
:root{--nn-desktop:#2f4a3e;--nn-desktop-deep:#24382f;--nn-paper:#e9e4d3;--nn-paper-raised:#f2eee0;--nn-paper-sunken:#dcd6c2;--nn-paper-shade:#cfc8b0;--nn-ink:#23211a;--nn-ink-muted:#5c5648;--nn-ink-on-accent:#f2eee0;--nn-accent:#0e4f34;--nn-accent-deep:#093824;--nn-accent-bright:#1e7a4e;--nn-accent-wash:#dbe3d6;--nn-red:#9c1f1f;--nn-red-wash:#ecdcd2;--nn-gilt:#8a6d2f;--nn-bevel-light:#fbf8ec;--nn-bevel-mid:#b5ad94;--nn-bevel-dark:#837b62;--nn-bevel-darkest:#44402f;--nn-lcd-bg:#0d1a12;--nn-lcd-text:#5fdd94;--nn-lcd-dim:#59a37c;--nn-lcd-red:#e0654f;--nn-raised:inset -1px -1px 0 var(--nn-bevel-darkest),inset 1px 1px 0 var(--nn-bevel-light),inset -2px -2px 0 var(--nn-bevel-dark),inset 2px 2px 0 var(--nn-paper-raised);--nn-sunken:inset -1px -1px 0 var(--nn-bevel-light),inset 1px 1px 0 var(--nn-bevel-darkest),inset -2px -2px 0 var(--nn-paper-raised),inset 2px 2px 0 var(--nn-bevel-dark)}
*{box-sizing:border-box}
body{margin:0;background:var(--nn-desktop);background-image:radial-gradient(ellipse at 50% 0%,var(--nn-desktop) 0%,var(--nn-desktop-deep) 100%);color:var(--nn-ink);font-family:Verdana,Geneva,Tahoma,sans-serif;font-size:12px;line-height:1.45;min-height:100vh;padding:14px}
.nn-window{background:var(--nn-paper);box-shadow:var(--nn-raised),4px 4px #0006;padding:3px;max-width:1180px;margin:0 auto 14px}
.nn-titlebar{display:flex;align-items:center;gap:6px;height:24px;padding:0 4px 0 8px;background:linear-gradient(90deg,var(--nn-accent-deep) 0%,var(--nn-accent) 55%,var(--nn-accent-bright) 100%);color:var(--nn-ink-on-accent);font-family:Tahoma,"MS Sans Serif",sans-serif;font-size:11px}
.nn-titlebar .glyphs{margin-left:auto;letter-spacing:2px}
.nn-menubar{display:flex;flex-wrap:wrap;gap:1px;padding:2px;font-family:Tahoma,sans-serif;font-size:11px}
.nn-menubar-item{padding:2px 10px;background:transparent}
.nn-body{padding:10px}
.nn-ticker{background:var(--nn-lcd-bg);box-shadow:var(--nn-sunken);overflow:hidden;padding:5px 0 4px;font-family:"Courier New",monospace;font-size:12px;color:var(--nn-lcd-text);white-space:nowrap}
.nn-ticker-track{display:inline-block;padding-left:100%;animation:tick 40s linear infinite}
@keyframes tick{to{transform:translateX(-100%)}}
.nn-up{color:var(--nn-lcd-text)} .nn-down{color:var(--nn-lcd-red)}
.nn-readouts{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:10px 0}
.nn-readout{background:var(--nn-lcd-bg);box-shadow:var(--nn-sunken);padding:8px 12px 9px}
.nn-readout-label{font-family:Tahoma,sans-serif;font-size:10px;letter-spacing:.1em;text-transform:uppercase;color:var(--nn-lcd-dim);margin-bottom:3px}
.nn-readout-value{font-family:"Courier New",monospace;font-size:18px;color:var(--nn-lcd-text)}
.nn-readout-value.down{color:var(--nn-lcd-red)}
.nn-readout-sub{font-family:"Courier New",monospace;font-size:10px;color:var(--nn-lcd-dim);margin-top:2px}
.nn-table{border-collapse:collapse;width:100%;font-size:11px}
.nn-table th{font-family:Tahoma,sans-serif;font-size:10px;text-align:left;background:var(--nn-paper);box-shadow:var(--nn-raised);padding:4px 8px 3px;white-space:nowrap}
.nn-table td{padding:4px 8px;border-bottom:1px solid var(--nn-paper-shade)}
.nn-table tr:hover td{background:var(--nn-accent-wash)}
.nn-num{font-family:"Courier New",monospace;text-align:right;white-space:nowrap}
.nn-pill{display:inline-block;padding:1px 7px;font-family:Tahoma,sans-serif;font-size:10px;box-shadow:var(--nn-raised);background:var(--nn-paper-raised)}
.nn-pill--open{background:var(--nn-accent-wash);color:var(--nn-accent-deep)}
.nn-pill--closed{background:var(--nn-red-wash);color:var(--nn-red)}
.p-up{color:var(--nn-accent-bright);font-weight:bold}
.p-down{color:var(--nn-red);font-weight:bold}
.nn-statusbar{display:flex;flex-wrap:wrap;gap:3px;padding:3px 2px 2px;font-family:Tahoma,sans-serif;font-size:10px}
.nn-statusbar-cell{box-shadow:inset 1px 1px 0 var(--nn-bevel-dark),inset -1px -1px 0 var(--nn-bevel-light);padding:3px 8px;background:var(--nn-paper-sunken)}
.nn-statusbar-cell--grow{flex:1}
.nn-led{width:8px;height:8px;border-radius:50%;display:inline-block;background:var(--nn-accent-bright);box-shadow:0 0 4px var(--nn-accent-bright);margin-right:5px;animation:blink 2s infinite}
@keyframes blink{50%{opacity:.55}}
.nn-tabs{display:flex;gap:2px;padding:0 10px}
.nn-tab{padding:4px 16px;font-family:Tahoma,sans-serif;font-size:11px;background:var(--nn-paper-sunken);cursor:pointer;border:0;box-shadow:var(--nn-raised)}
.nn-tab.active{background:var(--nn-paper);font-weight:bold}
.hidden{display:none}
.foot{font-size:10px;color:var(--nn-ink-muted);text-align:center;padding:8px}
</style>
</head>
<body>

<div class="nn-window">
  <div class="nn-titlebar"><span>Regime Engine — Position Terminal</span><span class="glyphs">_ □ ×</span></div>
  <div class="nn-menubar">
    <span class="nn-menubar-item">File</span><span class="nn-menubar-item">View</span>
    <span class="nn-menubar-item">Positions</span><span class="nn-menubar-item">History</span>
    <span class="nn-menubar-item">Help</span>
  </div>
  <div class="nn-body" style="padding:0 10px 6px">
    <div class="nn-ticker"><div class="nn-ticker-track" id="ticker">loading positions…</div></div>
    <div class="nn-readouts">
      <div class="nn-readout"><div class="nn-readout-label">Open Positions</div><div class="nn-readout-value" id="ro-open">—</div><div class="nn-readout-sub" id="ro-open-sub">—</div></div>
      <div class="nn-readout"><div class="nn-readout-label">Unrealized P/L</div><div class="nn-readout-value" id="ro-float">—</div><div class="nn-readout-sub" id="ro-float-sub">paper, per $1.000/posisi</div></div>
      <div class="nn-readout"><div class="nn-readout-label">Realized P/L</div><div class="nn-readout-value" id="ro-real">—</div><div class="nn-readout-sub" id="ro-real-sub">—</div></div>
      <div class="nn-readout"><div class="nn-readout-label">Market mcap 24h</div><div class="nn-readout-value" id="ro-mkt">—</div><div class="nn-readout-sub">global, gate K11(ii)</div></div>
      <div class="nn-readout"><div class="nn-readout-label">Equity P/L (total)</div><div class="nn-readout-value" id="ro-eq">—</div><div class="nn-readout-sub" id="ro-eq-sub">realized + unrealized</div></div>
      <div class="nn-readout"><div class="nn-readout-label">Winrate</div><div class="nn-readout-value" id="ro-wr">—</div><div class="nn-readout-sub" id="ro-wr-sub">—</div></div>
      <div class="nn-readout"><div class="nn-readout-label">Profit Factor</div><div class="nn-readout-value" id="ro-pf">—</div><div class="nn-readout-sub" id="ro-pf-sub">gross win / gross loss</div></div>
    </div>
    <div class="nn-tabs">
      <button class="nn-tab active" onclick="showTab('open',this)">Open Positions</button>
      <button class="nn-tab" onclick="showTab('closed',this)">Closed History</button>
    </div>
  </div>
  <div class="nn-body" id="tab-open">
    <div style="overflow-x:auto"><table class="nn-table">
      <thead><tr><th>Symbol</th><th>Regime</th><th>Entry</th><th>Last</th><th>P/L %</th><th>SL / Trail</th><th>Bars</th><th>Age</th></tr></thead>
      <tbody id="tb-open"></tbody>
    </table></div>
  </div>
  <div class="nn-body hidden" id="tab-closed">
    <div style="overflow-x:auto"><table class="nn-table">
      <thead><tr><th>Symbol</th><th>Regime</th><th>Entry</th><th>Exit</th><th>P/L %</th><th>P/L $</th><th>Exit Reason</th><th>When</th></tr></thead>
      <tbody id="tb-closed"></tbody>
    </table></div>
  </div>
  <div class="nn-statusbar">
    <span class="nn-statusbar-cell"><span class="nn-led"></span>ENGINE LIVE</span>
    <span class="nn-statusbar-cell" id="sb-gen">—</span>
    <span class="nn-statusbar-cell nn-statusbar-cell--grow" id="sb-live">prices: dexscreener · refresh 60s</span>
    <span class="nn-statusbar-cell">PAPER ONLY</span>
  </div>
</div>
<div class="foot">Regime Engine v2 · NetNet-style terminal · data: regime_state + journal · not financial advice</div>

<script>
const DATA = __DATA__;
const LIVE = {};
DATA.open.forEach(p => LIVE[p.token] = p.last_bar ?? p.entry);

function fmt(v){ if(v==null||isNaN(v)) return '—'; const a=Math.abs(v); if(a>=1000) return v.toLocaleString('id-ID',{maximumFractionDigits:2}); if(a>=1) return v.toFixed(4); return v.toFixed(8); }
function fmtUsd(p){ return '$'+fmt(p); }
function pnlClass(v){ return v>=0?'p-up':'p-down'; }

function render(){
  // open
  const tb = document.getElementById('tb-open'); tb.innerHTML='';
  let sumFloat=0, cnt=0, staleCnt=0;
  const tickItems=[];
  DATA.open.forEach(p=>{
    const now = LIVE[p.token] ?? p.last_bar ?? p.entry;
    const pct = (now/p.entry-1)*100;
    sumFloat+=pct; cnt++;
    // bar usang: last_bar dari state basi → P/L tidak live (K9 konteks)
    const barAgeH = (Date.now()/1000 - (p.bar_ts||0))/3600;
    const stale = barAgeH > 8;
    if (stale) staleCnt++;
    // K11-honesty: unrealized pakai harga live yang sama dgn kolom tabel
    const slDesc = p.trail_pct ? ('trail '+p.trail_pct+'% @ '+fmt(p.trail_peak)) : ('SL '+fmt(p.sl));
    tickItems.push(p.symbol+' '+(pct>=0?'+':'')+pct.toFixed(1)+'%'+(stale?' (stale)':''));
    tb.innerHTML += `<tr>
      <td><b><a href="https://dexscreener.com/robinhood/${p.token}" target="_blank" style="color:var(--nn-accent-deep);text-decoration:underline">${p.symbol}</a></b></td>
      <td><span class="nn-pill nn-pill--open">${p.regime}</span></td>
      <td class="nn-num">${fmt(p.entry)}</td>
      <td class="nn-num">${fmt(now)}${stale?' ⚠️':''}</td>
      <td class="nn-num ${pnlClass(pct)}">${pct>=0?'+':''}${pct.toFixed(1)}%</td>
      <td class="nn-num">${slDesc}</td>
      <td class="nn-num">${p.bars}/${p.max_bars}</td>
      <td class="nn-num">${Math.round((Date.now()/1000-p.opened_ts)/3600)}j</td>
    </tr>`;
  });
  // closed
  const tc = document.getElementById('tb-closed'); tc.innerHTML='';
  let realSum=0, wins=0;
  DATA.closed.forEach(c=>{
    realSum += (c.pnl_usd||0); if(c.outcome_pct>0) wins++;
    tc.innerHTML += `<tr>
      <td><b><a href="https://dexscreener.com/robinhood/${c.token}" target="_blank" style="color:var(--nn-accent-deep);text-decoration:underline">${c.symbol}</a></b></td>
      <td><span class="nn-pill nn-pill--closed">${c.regime}</span></td>
      <td class="nn-num">${fmt(c.entry)}</td>
      <td class="nn-num">${fmt(c.exit)}</td>
      <td class="nn-num ${pnlClass(c.outcome_pct)}">${c.outcome_pct>=0?'+':''}${c.outcome_pct.toFixed(1)}%</td>
      <td class="nn-num ${pnlClass(c.outcome_pct)}">${c.pnl_usd>=0?'+':''}$${fmt(Math.abs(c.pnl_usd))}</td>
      <td>${(c.exit_msg||'').slice(0,42)}</td>
      <td class="nn-num">${new Date(c.ts_exit*1000).toLocaleString('id-ID',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})}</td>
    </tr>`;
  });
  // readouts
  document.getElementById('ro-open').textContent = cnt;
  document.getElementById('ro-open-sub').textContent = DATA.closed.length + ' closed total';
  const rf = document.getElementById('ro-float');
  rf.textContent = (sumFloat>=0?'+':'')+sumFloat.toFixed(1)+'%';
  rf.className = 'nn-readout-value '+(sumFloat>=0?'':'down');
  document.getElementById('ro-float-sub').textContent = (sumFloat>=0?'+':'')+'$'+fmt(Math.abs(sumFloat*10))+' · '+cnt+' posisi'+(staleCnt?` · ${staleCnt} stale`:'');
  const rr = document.getElementById('ro-real');
  rr.textContent = (realSum>=0?'+':'')+'$'+fmt(Math.abs(realSum));
  rr.className = 'nn-readout-value '+(realSum>=0?'':'down');
  document.getElementById('ro-real-sub').textContent = (realSum>=0?'+':'')+realSum.toFixed(0)+' USD · '+wins+'W/'+(DATA.closed.length-wins)+'L';
  // K39: winrate + profit factor realtime (dari pnl_usd closed)
  let grossWin=0, grossLoss=0;
  DATA.closed.forEach(c=>{ const v=(c.pnl_usd||0); if(v>0) grossWin+=v; else grossLoss+=-v; });
  const wrPct = DATA.closed.length ? wins/DATA.closed.length*100 : 0;
  const pf = grossLoss>0 ? grossWin/grossLoss : (grossWin>0 ? 99 : 0);
  const rw = document.getElementById('ro-wr');
  rw.textContent = wrPct.toFixed(1)+'%';
  rw.className = 'nn-readout-value '+(wrPct>=45?'':(wrPct>=36?'':'down'));
  document.getElementById('ro-wr-sub').textContent = wins+'W/'+(DATA.closed.length-wins)+'L dari '+DATA.closed.length+' closed';
  const rp = document.getElementById('ro-pf');
  rp.textContent = pf.toFixed(2);
  rp.className = 'nn-readout-value '+(pf>=1?'':'down');
  document.getElementById('ro-pf-sub').textContent = pf>=1?'profitable zone':'below 1.0 = losing';
  const eq = realSum + sumFloat*10;
  const re = document.getElementById('ro-eq');
  re.textContent = (eq>=0?'+':'')+eq.toFixed(0)+' USD';
  re.className = 'nn-readout-value '+(eq>=0?'':'down');
  document.getElementById('ro-eq-sub').textContent = (eq>=0?'+':'')+eq.toFixed(1)+'% total paper';
  document.getElementById('ticker').textContent = tickItems.join('  ·  ') || 'no open positions';
  document.getElementById('sb-gen').textContent = 'generated '+new Date(DATA.generated*1000).toLocaleTimeString('id-ID');
}

async function fetchLive(){
  const addrs=[...new Set(DATA.open.map(p=>p.token))];
  for(let i=0;i<addrs.length;i+=25){
    try{
      const r=await fetch('https://api.dexscreener.com/latest/dex/tokens/'+addrs.slice(i,i+25).join(','));
      const d=await r.json();
      // K32: pilih pair LIQUIDITY TERBESAR per token (dulu last-write-wins →
      // pool junk \$1.3K menimpa pool utama → P/L palsu +836% kasus PIXELCAT)
      const best={};
      (d.pairs||[]).forEach(p=>{
        const addr=((p.baseToken||{}).address||'').toLowerCase();
        const px=parseFloat(p.priceUsd);
        const liq=parseFloat(((p.liquidity||{}).usd)||0);
        if(addr&&px){ if(!best[addr]||liq>best[addr].liq) best[addr]={px,liq}; }
      });
      Object.entries(best).forEach(([addr,v])=>{
        const key=Object.keys(LIVE).find(k=>k.toLowerCase()===addr)||addr;
        LIVE[key]=v.px;
      });
    }catch(e){console.warn('dexscreener err',e);}
  }
  render();
}
function showTab(which,btn){
  document.getElementById('tab-open').classList.toggle('hidden',which!=='open');
  document.getElementById('tab-closed').classList.toggle('hidden',which!=='closed');
  document.querySelectorAll('.nn-tab').forEach(b=>b.classList.remove('active'));
  btn.classList.add('active');
}
async function fetchMkt(){
  try{
    const r=await fetch('https://api.coingecko.com/api/v3/global');
    const d=await r.json();
    const pct=d.data.market_cap_change_percentage_24h_usd;
    const el=document.getElementById('ro-mkt');
    el.textContent=(pct>=0?'+':'')+pct.toFixed(1)+'%';
    el.className='nn-readout-value '+(pct>=-3?'':'down');
  }catch(e){}
}
render(); fetchLive(); fetchMkt();
setInterval(fetchLive,60000); setInterval(fetchMkt,300000);
</script></body></html>"""



# K80: journal validator — kontrak data dijaga otomatis
try:
    from journal_validator import validate_journal, format_report
except ImportError:
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from journal_validator import validate_journal, format_report

def main() -> int:
    open_pos, closed = collect()
    data = {"open": open_pos, "closed": closed, "generated": time.time()}
    html = HTML.replace("__DATA__", json.dumps(data, default=str))
    OUT.write_text(html, encoding="utf-8")
    print(f"dashboard: {OUT}")
    print(f"open={len(open_pos)} closed={len(closed)}")
    # K80: journal validator — kontrak data dijaga & dilaporkan tiap regen
    try:
        from journal_validator import validate_journal_file, format_report
        rep = validate_journal_file(str(JOURNAL))
        print(format_report(rep))
    except Exception as _e:  # validator tidak boleh mematikan dashboard
        print(f"[K80 VALIDATOR] skipped: {_e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
