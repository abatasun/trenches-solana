# -*- coding: utf-8 -*-
"""[A 07/10] regime_data_health.py — CEK KESEHATAN DATA REGIME (READ-ONLY, offline).

Satu perintah, cocokkan 4 sumber yang selama ini terpisah:
  journal (SELL)  <->  logs/regime_exit_diag.csv  <->  logs/regime_verify.csv  <->  state/*.json
Tidak menyentuh state/journal, tidak restart, tidak network (cepat).
Exit code 0 = semua PASS, 1 = ada FAIL.

Pakai:
  PY=D:/bots/eth-usdc-base-bot/.venv/Scripts/python.exe
  "$PY" -X utf8 tools/regime_data_health.py
  "$PY" -X utf8 tools/regime_data_health.py --days 30
"""
from __future__ import annotations
import argparse
import csv
import glob
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "logs")
WIB = timezone(timedelta(hours=7))
# Batas resmi jendela "pasca-gate" (27/09/2026 06:50 WIB) — angka laporan 07/10 direproduksi dari sini.
GATE_TS = 1790466600
JRN = os.path.join(LOG, "regime_journal.csv")

sys.path.insert(0, os.path.join(ROOT, "tools"))                   # loader sidecar bersama
from journal_sidecar import load_corrections, usd_real             # noqa: E402
_CORR = load_corrections()                     # KOREKSI 09/10: usd as-written -> usd_real
DIAG = os.path.join(LOG, "regime_exit_diag.csv")
VER = os.path.join(LOG, "regime_verify.csv")
STATE = os.path.join(LOG, "regime_state")
TOL_BAR_MISS = 180      # detik: jarak maks journal SELL <-> baris diag
ARTEFAK = ("0x385f4f",)   # artefak basis/unit K96; write-off orphan lot TIDAK dibuang (dinilai ulang)
TP_MULT, SL_MULT = 1.40, 0.80

R = []   # hasil: (level, kode, pesan)


def add(lv, code, msg):
    R.append((lv, code, msg))


def fnum(x, d=0.0):
    try:
        return float(str(x).strip())
    except Exception:
        return d


def rows(path):
    if not os.path.exists(path):
        return [], []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        hdr = list(rd.fieldnames or [])
        return hdr, [r for r in rd]


def hdr_of(path):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return [c.strip() for c in (f.readline() or "").lstrip("\ufeff").rstrip("\r\n").split(",") if c.strip()]


def tok(x):
    return (x or "").strip()[:16]


def diag_ts(x):
    """'2026-10-07 17:52:14' (WIB) -> epoch."""
    try:
        return int(datetime.strptime(x.strip()[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=WIB).timestamp())
    except Exception:
        return 0


def wib(ts):
    return datetime.fromtimestamp(int(ts), WIB).strftime("%d/%m %H:%M")


def line(lv, code, msg):
    print("  %-4s %-16s %s" % (lv, code, msg))


# ── C1: rekaman exit (journal SELL -> baris diag) ─────────────────────────────
def c1_coverage(hdr_j, jr, hdr_d, dr, days):
    j_ts = "ts" if "ts" in hdr_j else hdr_j[0]
    j_tok = "token" if "token" in hdr_j else "token16"
    j_kind = "event_kind" if "event_kind" in hdr_j else "kind"
    j_sym = "symbol" if "symbol" in hdr_j else "sym"
    d_ts = [x for x in hdr_d if x.startswith("ts")]
    d_tok = [x for x in hdr_d if "token" in x]
    d_kind = [x for x in hdr_d if x in ("kind", "event_kind")]
    d_sym = [x for x in hdr_d if x in ("sym", "symbol")]
    dt = diag_ts(dr[0][d_ts[0]]) if (dr and d_ts) else 0
    t0 = dt if dt else int(time.time()) - days * 86400
    dts = [(tok(r[d_tok[0]]), diag_ts(r[d_ts[0]]), r) for r in dr]
    sells = [r for r in jr if str(r.get(j_kind, "")).upper() == "SELL" and fnum(r.get(j_ts)) >= t0]
    hilang = []
    for s in sells:
        t, tt = tok(s.get(j_tok)), int(fnum(s.get(j_ts)))
        hit = [x for x in dts if x[0] == t and abs(x[1] - tt) <= TOL_BAR_MISS]
        if not hit:
            hilang.append(s)
    add("OK" if not hilang else "FAIL", "C1 REKAMAN",
        "%d SELL sejak %s | terekam %d | hilang %d" % (len(sells), wib(t0), len(sells) - len(hilang), len(hilang)))
    for s in hilang[:5]:
        add("FAIL", "C1 HILANG", "%s %s %s usd=%s" % (wib(fnum(s.get(j_ts))), tok(s.get(j_tok)), s.get(j_sym, ""), s.get("usd")))
    return t0


# ── C2: verdict tiap baris diag ───────────────────────────────────────────────
# [B 07/10] verdict yg SUDAH terverifikasi (pool bot dikenal). FILL_* = data sah,
# hanya fill-nya di ujung bucket (wick) → jangan dihitung sbg "suspect data".
_VERIFIED = {"MATCH", "MATCH_GT_POOL", "FILL_IN_BUCKET", "FILL_AT_BUCKET_EDGE",
             "PRICE_DS_OK_GT_MISSING", "NEEDS_GT_OWN_POOL"}
_FILL_OK = {"FILL_IN_BUCKET", "FILL_AT_BUCKET_EDGE"}


def c2_verdict(hdr_d, dr, hdr_v, vr):
    gt = [x for x in hdr_v if "token" in x]
    vd = [x for x in hdr_v if x == "verdict"]
    tc0 = [x for x in hdr_d if "token" in x]
    tc = tc0[0] if tc0 else "token16"
    if not vd:
        add("FAIL", "C2 VERDICT", "kolom verdict tidak ada di regime_verify.csv (header korup?)")
        return {}
    got = {}
    for r in vr:
        got.setdefault(tok(r.get(gt[0]) if gt else ""), []).append(r.get(vd[0], "?"))
    tally, belum, bad, flagd = {}, [], [], []
    for r in dr:
        t = tok(r.get(tc))
        if str(r.get("kind", "")).upper() != "EXIT":
            continue
        v = got.get(t)
        if not v:
            belum.append(r)
            continue
        v = v[-1]
        tally[v] = tally.get(v, 0) + 1
        if v in _FILL_OK:
            flagd.append((r, v))        # data terverifikasi; kualitas fill ekstrem
        elif v != "MATCH":
            bad.append((r, v))
    add("OK" if not belum else "WARN", "C2 VERDICT",
        "EXIT=%d | verdict: %s | belum diverifikasi=%d" % (len([r for r in dr if str(r.get('kind', '')).upper() == 'EXIT']), tally or "-", len(belum)))
    for r, v in bad[:5]:
        add("WARN", "C2 " + v, "%s %s %s" % (r.get("ts_wib"), tok(r.get(tc)), r.get("sym")))
    for r, v in flagd[:5]:
        add("OK", "C2 " + v, "%s %s %s (data terverifikasi; fill di ujung bucket)" % (
            r.get("ts_wib"), tok(r.get(tc)), r.get("sym")))
    for r in belum[:5]:
        add("WARN", "C2 BELUM", "%s %s %s" % (r.get("ts_wib"), tok(r.get(tc)), r.get("sym")))
    return got


# ── C3: sanity state — TP/SL tiap posisi open (standing order: semua wajib ter-enroll) ──
def _pos_items(sp):
    """strategy_pos bisa flat (1 posisi) atau dict token->posisi."""
    if not isinstance(sp, dict):
        return []
    if any(k in sp for k in ("price", "entry_px", "entry_price", "tp_px")):
        return [("<flat>", sp)]
    return [(k, v) for k, v in sp.items() if isinstance(v, dict)]


def _g(d, *names):
    for n in names:
        for k in d:
            if k.lower() == n:
                return d[k]
    return None


def c3_state():
    files = sorted(glob.glob(os.path.join(STATE, "*.json")))
    n_open, bad_tp, bad_sl, no_sl = 0, [], [], []
    mx_now, mx_bar = 0.0, 0.0
    for fp in files:
        try:
            with open(fp, "r", encoding="utf-8-sig") as f:
                js = json.load(f)
        except Exception:
            continue
        mx_now = max(mx_now, fnum(js.get("now_ts")))
        bl = js.get("bars_4h") or []
        if bl and isinstance(bl[-1], (list, tuple)):
            mx_bar = max(mx_bar, fnum(bl[-1][0]))
        for key, p in _pos_items(js.get("strategy_pos")):
            px = fnum(_g(p, "price", "entry_px", "entry_price", "px"))
            tp = fnum(_g(p, "tp_px", "tp", "tp_price"))
            sl = fnum(_g(p, "sl_px", "sl", "sl_price"))
            if px <= 0:
                continue
            n_open += 1
            tag = "%s %s" % (key[:14] if key != "<flat>" else "", os.path.basename(fp)[:22])
            if not tp:
                bad_tp.append((tag, "TP KOSONG"))
            elif abs(tp / px - TP_MULT) > 0.03:
                bad_tp.append((tag, "tp/px=%.3f" % (tp / px)))
            if not sl:
                no_sl.append((tag, "SL KOSONG"))
            elif abs(sl / px - SL_MULT) > 0.06:
                bad_sl.append((tag, "sl/px=%.3f" % (sl / px)))
    add("OK" if n_open else "WARN", "C3 STATE", "%d posisi open ter-enroll TP/SL" % n_open)
    for t, m in bad_tp[:6]:
        add("FAIL", "C3 TP", "%s %s" % (t, m))
    for t, m in no_sl[:6]:
        add("FAIL", "C3 TANPA SL", "%s %s" % (t, m))
    for t, m in bad_sl[:6]:
        add("WARN", "C3 SL", "%s %s" % (t, m))
    return n_open, mx_now, mx_bar


# ── C4: basis jurnal (harga dicatat) vs harga keputusan diag ──────────────────
def c4_basis(hdr_j, jr, hdr_d, dr):
    j_ts, j_tok = ("ts" if "ts" in hdr_j else hdr_j[0]), ("token" if "token" in hdr_j else "token16")
    j_kind = "event_kind" if "event_kind" in hdr_j else "kind"
    j_px = "price" if "price" in hdr_j else "px"
    tc = [x for x in hdr_d if "token" in x]
    tc = tc[0] if tc else "token16"
    ev = "ev_price" if "ev_price" in hdr_d else "live_px"
    n, dev = 0, []
    for r in dr:
        if str(r.get("kind", "")).upper() != "EXIT":
            continue
        t, ts = tok(r.get(tc)), diag_ts(r.get("ts_wib"))
        cand = [x for x in jr if tok(x.get(j_tok)) == t and str(x.get(j_kind, "")).upper() == "SELL"
                and abs(int(fnum(x.get(j_ts))) - ts) <= TOL_BAR_MISS]
        if not cand:
            continue
        a, b = fnum(cand[-1].get(j_px)), fnum(r.get(ev))
        if a <= 0 or b <= 0:
            continue
        n += 1
        d = abs(b / a - 1) * 100
        if d > 1.0:
            dev.append((r.get("ts_wib"), t, a, b, d))
    add("OK" if not dev else "WARN", "C4 BASIS",
        "%d exit dibandingkan (jurnal vs diag) | deviasi >1%%: %d" % (n, len(dev)))
    for w, t, a, b, d in dev[:6]:
        add("WARN", "C4 DIRTY", "%s %s jurnal=%.6g diag=%.6g dev=%.1f%%" % (w, t, a, b, d))


# ── C5: kesegaran data (bar/jurnal basi = engine mati/hang) ───────────────────
def c5_fresh(hdr_j, jr, stats):
    j_ts = "ts" if "ts" in hdr_j else hdr_j[0]
    mx = max([int(fnum(r.get(j_ts))) for r in jr] or [0])
    age = (time.time() - mx) / 3600.0 if mx else 999
    lv = "OK" if age < 2 else ("WARN" if age < 8 else "FAIL")
    add(lv, "C5 FRESH", "jurnal terbaru %s (%.1f jam lalu)" % (wib(mx) if mx else "-", age))
    n_open, mx_now, mx_bar = stats
    if mx_bar:
        a = (time.time() - mx_bar) / 3600.0
        add("OK" if a < 9 else "WARN", "C5 BAR",
            "bar 4h terbaru di state %s (%.1f jam lalu%s)" % (wib(mx_bar), a, "" if a < 9 else " — BASI"))
    else:
        add("WARN", "C5 BAR", "bars_4h kosong di state (kesegaran bar tak bisa dicek)")
    if mx_now:
        add("OK", "C5 NOW_TS", "now_ts state terbaru %s" % wib(mx_now))
    # [a 07/10] cek NYATA: gate_ts harus tersimpan di state (dulu WARN permanen buta)
    try:
        _n = _ng = 0
        for _f in os.listdir(STATE):
            if not _f.endswith(".json"):
                continue
            _n += 1
            try:
                with open(os.path.join(STATE, _f), "r", encoding="utf-8") as _fh:
                    if (json.load(_fh) or {}).get("gate_ts"):
                        _ng += 1
            except Exception:
                pass
        if _ng:
            add("OK", "C5 PERSIST", "gate_ts tersimpan utk %d/%d token (gate 'n bar' selamat dari restart)" % (_ng, _n))
        else:
            add("WARN", "C5 PERSIST", "gate_ts belum ada di state mana pun (%d token) — cek engine sudah pakai build [a]" % _n)
    except Exception as e:
        add("WARN", "C5 PERSIST", "gagal periksa gate_ts: %s" % str(e)[:50])


# ── C6: ledger realisasi (apa adanya vs bersih artefak vs buang exit suspect) ──
def _stat(rs, hdr_j):
    usd = [fnum(r.get("usd")) for r in rs]
    w = [x for x in usd if x > 0]
    l = [x for x in usd if x < 0]
    n = len(usd)
    pf = (sum(w) / abs(sum(l))) if l else (999 if w else 0.0)
    wr = 100.0 * len(w) / n if n else 0.0
    return n, len(w), len(l), wr, pf, sum(usd)


def c6_ledger(hdr_j, jr, t0, hdr_v, vr):
    j_ts = "ts" if "ts" in hdr_j else hdr_j[0]
    j_tok = "token" if "token" in hdr_j else "token16"
    j_sym = "symbol" if "symbol" in hdr_j else "sym"
    j_kind = "event_kind" if "event_kind" in hdr_j else "kind"
    vd = [x for x in hdr_v if x == "verdict"]
    suspect, tally = set(), {}
    for r in vr:
        v = r.get(vd[0], "?") if vd else "?"
        tally[v] = tally.get(v, 0) + 1
        if v not in _VERIFIED:
            tk = [x for x in hdr_v if "token" in x]
            suspect.add(tok(r.get(tk[0]) if tk else ""))
    sells = [r for r in jr if str(r.get(j_kind, "")).upper() == "SELL"
             and fnum(r.get(j_ts)) >= t0 and fnum(r.get("usd")) != 0]
    # [fix 07/10] write-off orphan lot BUKAN artefak harga: lot-nya nyata (modal dipakai)
    # & memang rugi — hanya jumlahnya salah (−100%). Nilai ulang di harga exit kerabatnya
    # (SELL token sama dgn outcome nyata; boleh di luar jendela krn tulis-buku menyusul).
    adj = []
    for r in sells:
        rr = dict(r)
        if "WRITE-OFF ORPHAN LOT" in str(r.get("msg") or "").upper() and fnum(r.get("usd")) <= -900:
            _tk = tok(r.get(j_tok))
            _sib = [s for s in jr if str(s.get(j_kind, "")).upper() == "SELL"
                    and tok(s.get(j_tok)) == _tk and s is not r
                    and fnum(s.get("outcome_pct")) != 0 and "WRITE-OFF" not in str(s.get("msg") or "").upper()]
            if _sib:
                _o = fnum(_sib[-1].get("outcome_pct"))
                rr["usd"] = 1000.0 * _o / 100.0
                add("OK", "C6 REPRICE %s" % (r.get(j_sym) or _tk),
                    "write-off orphan lot dinilai ulang: %s -> %+.2f (kerabat %+.2f%%)" % (r.get("usd"), rr["usd"], _o))
        if _CORR:                                        # KOREKSI 09/10: baris phantom/unit
            _w = fnum(r.get("usd")) or 0.0
            _c = usd_real(_CORR, fnum(r.get(j_ts)) or 0, tok(r.get(j_tok)), _w)
            if _c != _w:
                rr["usd_written"] = _w
                rr["usd"] = _c
                add("OK", "C6 KOREKSI %s" % (r.get(j_sym) or tok(r.get(j_tok))),
                    "sidecar: as-written %+.2f -> %+.2f (unit/px junk)" % (_w, _c))
        adj.append(rr)
    ai = {i for i, r in enumerate(adj)
          if (r.get(j_sym, "").upper() in ARTEFAK or tok(r.get(j_tok)).startswith(ARTEFAK[-1]))}
    art = [adj[i] for i in sorted(ai)]
    bersih = [r for i, r in enumerate(adj) if i not in ai]
    ver = [r for r in bersih if tok(r.get(j_tok)) not in suspect]
    for tag, rs, exp in (("APA ADANYA     ", sells, "n>=20"), ("BERSIH ARTEFAK ", bersih, "n>=20"),
                         ("BUANG SUSPECT  ", ver, "n>=20")):
        n, w, l, wr, pf, tot = _stat(rs, hdr_j)
        okc = (pf >= 1.20) and (wr >= 40.0) and (n >= 20)
        add("OK" if okc else "WARN", "C6 " + tag.strip(),
            "n=%-3d W=%-2d L=%-2d WR=%5.1f%% PF=%5.2f PnL=%+9.2f  T3 %s" % (n, w, l, wr, pf, tot, "LOLOS" if okc else "belum"))
    add("OK", "C6 ARTEFAK", "%d baris dibuang: %s" % (len(art), ", ".join("%s %s" % (r.get(j_sym), r.get("usd")) for r in art[:4]) or "-"))
    add("OK" if not suspect else "WARN", "C6 SUSPECT", "%d exit ber-verdict non-MATCH dibuang: %s" % (len(suspect), ",".join(sorted(suspect)[:4]) or "-"))


# ── C7: integritas header/kolom CSV (deteksi baris misalign = gagal senyap) ────
def c7_files():
    exp = {DIAG: ["ev_src", "ev_price_raw", "ev_pct_raw", "fill_vs_raw_pct"],
           VER: ["n_pools", "px_min", "px_max", "spread_pct", "quote", "pool_hit", "pool_hit_gt", "bar_src"]}
    for path, need in exp.items():
        if not os.path.exists(path):
            add("FAIL", "C7 " + os.path.basename(path), "file tidak ada")
            continue
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            rd = csv.reader(f)
            h = next(rd, [])
            bad = [i for i, r in enumerate(rd, 2) if len(r) != len(h)]
        miss = [c for c in need if c not in h]
        # [B 07/10] baris duplikat (token, bar) = verdict basi menumpuk (bug --redo non-replace)
        dup = 0
        if "token16" in h and "bar_ts_wib" in h:
            with open(path, "r", encoding="utf-8-sig", newline="") as f2:
                ks = [(str(r.get("token16", "")).strip(), str(r.get("bar_ts_wib", "")).strip())
                      for r in csv.DictReader(f2)]
            dup = len(ks) - len(set(ks))
        if miss:
            add("FAIL", "C7 " + os.path.basename(path), "kolom hilang: %s" % ",".join(miss))
        elif bad:
            add("FAIL", "C7 " + os.path.basename(path), "header %d kol tapi baris %s beda jumlah kolom (misalign)" % (len(h), bad[:5]))
        else:
            add("OK", "C7 " + os.path.basename(path), "%d kolom, semua baris sejajar" % len(h))
            if dup:
                add("WARN", "C7 DUP " + os.path.basename(path),
                    "%d baris duplikat (token,bar) — verdict basi menumpuk" % dup)


# ── C9: lane SHADOW C — ledger eksekusi bersih + kriteria nyalakan C lagi ─────
SHADOW_N = 20   # [A 07/10] kriteria yang disepakati: 20 trade shadow


def c9_shadow():
    """[A 07/10] Entry C ditahan (`c_entry_disabled`) → trade C dilacak TERPISAH.

    Kriteria: 20 trade shadow dgn PF >= 1,20 → C dinyalakan lagi; kalau < 1 →
    C dimatikan permanen (fokus lane D). Juga cek kebocoran ke jurnal utama.
    """
    SH = os.path.join(os.path.dirname(JRN), "regime_shadow_journal.csv")
    leak = 0
    with open(JRN, "r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if "[SHADOW C]" in str(r.get("msg") or ""):
                leak += 1
    if leak:
        add("FAIL", "C9 LEAK", "%d baris [SHADOW C] bocor ke jurnal UTAMA (harus 0)" % leak)
    if not os.path.exists(SH):
        add("OK", "C9 SHADOW C", "lane aktif — belum ada trade shadow (menunggu kandidat C lolos gate)")
        return
    with open(SH, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
        hdr = list(rows[0].keys()) if rows else []
    sells = [r for r in rows if str(r.get("event_kind", "")).upper() == "SELL" and fnum(r.get("usd")) != 0]
    opens = len([r for r in rows if str(r.get("event_kind", "")).upper() == "BUY"]) - len(sells)
    if not sells:
        add("OK", "C9 SHADOW C", "0 trade shadow selesai | buy tercatat=%d | tunggu exit" % max(opens, 0))
        return
    n, w, l, wr, pf, tot = _stat(sells, hdr)
    if n >= SHADOW_N:
        okc = pf >= 1.20
        add("OK" if okc else "WARN", "C9 SHADOW C",
            "n=%d/%d WR=%.1f%% PF=%.2f PnL=%+.2f → kriteria TERPENUHI: C %s" % (
                n, SHADOW_N, wr, pf, tot, "NYALAKAN LAGI" if okc else "matikan permanen"))
    else:
        add("OK", "C9 SHADOW C", "n=%d/%d WR=%.1f%% PF=%.2f PnL=%+.2f | buy tercatat=%d" % (
            n, SHADOW_N, wr, pf, tot, max(opens + n, 0)))


# ── C8: gate basis ENTRY (K97) — terpasang? tercatat? ada yg bocor di shadow? ──
GATE = os.path.join(os.path.dirname(DIAG), "regime_entry_gate.csv")


def _gate_epoch(s):
    try:
        return int(datetime.strptime(str(s).strip()[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=WIB).timestamp())
    except Exception:
        return 0


def c8_gate(hdr_j=None, jr=None):
    """[C 07/10] K97: pastikan tiap kandidat entry punya keputusan basis tercatat.

    SHADOW LEAK hanya dilaporkan bila kandidat itu BENAR-BENAR masuk (ada BUY di
    jurnal pada bar/jam yg sama). Kandidat basis-aneh yg diblokir gate lain di
    rantai (K84/K89/...) → OK, bukan temuan.
    """
    if not os.path.exists(GATE):
        add("OK", "C8 GATE", "belum ada kandidat entry sejak K97 dipasang (file belum dibuat)")
        return
    with open(GATE, "r", encoding="utf-8-sig", newline="") as f:
        g = list(csv.DictReader(f))
    if not g:
        add("OK", "C8 GATE", "file ada, 0 baris")
        return
    hdr_j = hdr_j or []
    jr = jr or []
    j_tok = "token" if "token" in hdr_j else "token16"
    j_kind = "event_kind" if "event_kind" in hdr_j else "kind"
    buys = [(str(r.get(j_tok, "")).strip().lower(), int(fnum(r.get("ts"))))
            for r in jr if str(r.get(j_kind, "")).upper() == "BUY"]

    def _masuk(t16, t_ep):
        for tk, ts in buys:
            if tk and t_ep and t16.lower().startswith(tk) and abs(ts - t_ep) <= 900:
                return True
        return False

    tal, leak, blocked, nodata = {}, [], [], 0
    for r in g:
        v = (r.get("verdict") or "?").strip()
        tal[v] = tal.get(v, 0) + 1
        if v in ("STALE_BASIS", "OFF_MARKET") and str(r.get("enforced")) == "0":
            (leak if _masuk(r.get("token16", ""), _gate_epoch(r.get("ts_wib"))) else blocked).append(r)
        if v == "OK_NO_DATA":
            nodata += 1
    add("OK", "C8 GATE", "%d kandidat entry dinilai | verdict: %s" % (len(g), tal))
    for r in leak[:4]:
        add("WARN", "C8 SHADOW LEAK", "%s %s %s dev=%s%% — MASUK krn gate SHADOW" % (
            r.get("ts_wib"), tok(r.get("token16")), r.get("sym"), r.get("dev_pct")))
    for r in blocked[:4]:
        add("OK", "C8 tertahan", "%s %s %s dev=%s%% basis-aneh, tapi diblokir gate lain di rantai" % (
            r.get("ts_wib"), tok(r.get("token16")), r.get("sym"), r.get("dev_pct")))
    if leak:
        add("WARN", "C8 SHADOW", "%d entry basis-aneh LOLOS (enforce=0). Flip cfg.gate_entry_enforce bila siap blokir." % len(leak))
    if nodata:
        add("WARN", "C8 NO-DATA", "%d kandidat lolos tanpa pembanding pasar (fail-open) — cek probe DexScreener" % nodata)


def gate_report(hdr_j, jr, t0):
    """[C 07/10] Ringkasan gate K97 (read-only, tanpa cron)."""
    if not os.path.exists(GATE):
        print("GATE K97: belum ada kandidat entry tercatat.")
        return
    with open(GATE, "r", encoding="utf-8-sig", newline="") as f:
        g = [r for r in csv.DictReader(f) if _gate_epoch(r.get("ts_wib")) >= (t0 or 0)]
    jt = [x for x in hdr_j if "token" in x]
    jk = [x for x in hdr_j if "kind" in x.lower()]
    buys = [(str(r.get(jt[0]) if jt else "").strip(), int(float(r.get("ts") or 0)))
            for r in jr if str(r.get(jk[0]) if jk else "").upper() == "BUY"]
    print("GATE K97 | %d kandidat entry dinilai" % len(g))
    for r in g:
        tk = str(r.get("token16") or "")
        v = (r.get("verdict") or "").strip()
        # [fix 07/10] WAJIB batasi waktu ±900s: tanpa itu, BUY lama dgn token sama
        # bikin label "MASUK" palsu (kasus CHONK 0x717d38 — aslinya diblokir K81).
        masuk = any(b and tk.startswith(b)
                    and abs(_gate_epoch(r.get("ts_wib")) - t) <= 900 for b, t in buys)
        print("  %s %-8s %-14s dev=%-8s hit=%s %s" % (str(r.get("ts_wib"))[5:16], tk[:8], v,
              r.get("dev_pct"), r.get("pool_hit"), "MASUK" if masuk else "tidak masuk"))
    na = len([1 for r in g if (r.get("verdict") or "").strip() in ("STALE_BASIS", "OFF_MARKET")])
    print("  basis aneh %d/%d | mode SHADOW (enforce belum aktif)" % (na, len(g)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=0, help="jendela N hari terakhir (0 = pakai batas pasca-gate)")
    ap.add_argument("--since", default="", help="awal jendela WIB 'YYYY-MM-DD HH:MM' (menimpa --days)")
    ap.add_argument("--gate", action="store_true", help="[C] ringkasan gate K97 (basis entry)")
    a = ap.parse_args()
    if a.since:
        t0 = int(datetime.strptime(a.since.strip()[:16], "%Y-%m-%d %H:%M").replace(tzinfo=WIB).timestamp())
        win = "sejak " + a.since.strip()
    elif a.days:
        t0 = int(time.time()) - a.days * 86400
        win = "%d hari" % a.days
    else:
        t0 = GATE_TS
        win = "pasca-gate (sejak %s WIB)" % wib(GATE_TS)
    if a.gate:
        _hj, _jj = rows(JRN)
        gate_report(_hj, _jj, 0 if not (a.days or a.since) else t0)
        sys.exit(0)
    hdr_j, jr = rows(JRN)
    hdr_d, dr = rows(DIAG)
    hdr_v, vr = rows(VER)
    nst = len(glob.glob(os.path.join(STATE, "*.json")))
    print("=" * 78)
    print("CEK KESEHATAN DATA REGIME  |  %s WIB  |  jendela %s"
          % (datetime.now(WIB).strftime("%d/%m/%Y %H:%M"), win))
    print("=" * 78)
    print("  sumber: journal=%d | exit_diag=%d | verify=%d | state=%d" % (len(jr), len(dr), len(vr), nst))
    if not jr:
        add("FAIL", "C0 SUMBER", "journal kosong/tidak terbaca")
    else:
        c7_files()
        c8_gate(hdr_j, jr)
        c9_shadow()
        c1_coverage(hdr_j, jr, hdr_d, dr, a.days)
        c2_verdict(hdr_d, dr, hdr_v, vr)
        stats = c3_state()
        c4_basis(hdr_j, jr, hdr_d, dr)
        c5_fresh(hdr_j, jr, stats)
        c6_ledger(hdr_j, jr, t0, hdr_v, vr)
    print("-" * 78)
    for lv, code, msg in R:
        line(lv, code, msg)
    nf = len([1 for lv, _, _ in R if lv == "FAIL"])
    nw = len([1 for lv, _, _ in R if lv == "WARN"])
    print("-" * 78)
    print("  RINGKASAN: %d OK | %d WARN | %d FAIL" % (len(R) - nf - nw, nw, nf))
    print("  VERDICT: " + ("SEHAT — tidak ada kegagalan senyap." if not nf else
                           "ADA MASALAH — lihat baris FAIL di atas."))
    print("  Catatan: cek ini READ-ONLY. Verdict harga baru butuh: tools/regime_verify.py --last 5")
    sys.exit(1 if nf else 0)


if __name__ == "__main__":
    main()
