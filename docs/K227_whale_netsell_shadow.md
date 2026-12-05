# K227 — Whale Net-Sell Shadow (spec prereg, 04/12/2026)

Sumber: kajian ChatGPT "Hidden Distribution & Whale Intelligence v1.0" (share
6b126c93). Vonis kajian: arah benar, spec overengineered. Yang diambil HANYA
gate biner whale net-sell — bukan skor 0-100 berbobot (pola analyzer 6-komponen
yang gagal prereg OOS 27/11 — pelajaran: gate 2-param > skor berbobot).

## Prereg (dikunci sebelum data — TIDAK boleh diubah setelah data masuk)

**Definisi whale (per token, window gulir 1 jam):**
wallet dengan TOTAL SELL ≥ $500 dalam window. Threshold absolut USD, bukan
percentile (percentile selalu menciptakan "whale" di token sepi).
Sensitivitas 250/1000 dilaporkan di evaluasi, keputusan tetap 500.

**Metrik shadow (dihitung di seller_exhaustion_gt.feed_trades, dari raw
events window 1j yang sudah tersimpan — nol call API baru):**
- `whale_sell_usd`  : total USD jual dari wallet whale
- `n_whale_sellers` : jumlah wallet whale
- `whale_sell_share`: whale_sell_usd / sell_1h (0..1, None jika sell_1h <= 0)
- `whale_net_sell`  : whale_sell_share >= 0.5 AND n_whale_sellers >= 1
- `px_chg_pct`      : perubahan harga % vs rec cycle sebelumnya (proxy
  fragilitas pool untuk gate absorption K229)

**Sifat:** SHADOW/LOG-ONLY. Tidak mengubah `has_signal`, tidak memblokir
entry apa pun. Field tambahan di rec/cand/pair row jsonl GT
(`regime_seller_exhaustion_gt.jsonl`).

**Vonis gate (evaluasi nanti, syarat standar kajian SOL):**
kohort = pair_gt rows (fwd 20-72j). Bandingkan fwd_ret kelompok
`has_signal=True & whale_net_sell=True` vs `False`:
- Gate diterima bila: memperbaiki PF kept di TRAIN **dan** OOS (split waktu,
  blok utuh), PF kept OOS ≥ 1,2, n kept ≥ 20 per split, rentang data ≥ 7 hari.
- Gagal salah satu → gate DITOLAK, field tetap dicatat (data terus menumpuk).

## Gate lain dari kajian (spec, BELUM dibangun — butuh sentuhan call site)

**K228 LP-outflow guard (pasca-entry):** catat LP USD saat entry (engine sudah
punya `_lp_now` di call site K217b); saat pairing/exit-check, LP turun > 30%
dari LP entry = sinyal rug-pull early → exit cepat. Butuh: pass `liq_usd` ke
`pair_gt` (1 baris di engine) → K228 kalau K227 selesai.
**K229 absorption/fragility:** `px_chg_pct` (sudah dicatat K227) vs netflow
per cycle; entry skip bila sell kecil (<$300) menjatuhkan px > 5% (pool
degenerate). Vonis dari data K227 dulu — baru dibangun kalau dose-response
kelihatan.

## Implementasi
- Modul: `src/regime/seller_exhaustion_gt.py` (extend, tanpa ubah engine.py)
- Test: `tests/test_k227_whale_netsell.py`
- Rollback: hapus field di modul; jsonl lama tetap valid (field ekstra diabaikan).
- Live pickup: butuh restart engine SOL (elevated) — TIDAK dilakukan otomatis.
