# PREREG K230 — Conviction-Weighted Sizing Shadow (04/12/2026)

Sumber: diskusi operator "sizing based layak dibangun di bot regime?" (04/12).
Pola diambil dari stage-B share GPT (bs_ratio ≥ 1,3 AND vol_ratio ≥ 1,5 —
angka dibekukan dari prereg K218, BUKAN hasil tuning baru) + field whale K227.
Pelajaran yang dianut: gate 2-param > skor berbobot; kompleksitas kalah OOS.

## RUANG LINGKUP (dibekukan sebelum data masuk)

* HANYA sisi SIZING sebagai shadow counterfactual. NOL efek ke has_signal,
  executor, jurnal trade engine, atau sizing live.
* Sizing dasar TIDAK disentuh dan menjadi baseline pembanding:
  tier mcap K142/K226 (50/100/500/500) + K124 retrace ×0,5 (lane C) + RH floor/depth.
* Objek ukur: entry engine yang SUDAH terjadi (has_signal=True) —
  "kalau size-nya dibobot konviksi, apakah Σ pnl per gelombang membaik?"

## MULTIPLIER (angka dibekukan — dari sumber di atas, bukan hasil data)

* ×1,5  : bs_ratio ≥ 1,3 AND vol_ratio ≥ 1,5 (satu rec cycle, dari cand_gt)
* ×0,5  : whale_net_sell=True (definisi presisi K227: whale_sell_share ≥ 0,5
          AND n_whale_sellers ≥ 1, window 1j)
* ×1,0  : selain itu
* Prioritas kalau keduanya terpenuhi: ×0,5 menang (defensif — sesuai doktrin
  sistem defensif, bukan sistem max-return).
* would_size_usd = tier_usd(mcap di rec row, fungsi sizing_tier() yang sama,
  TANPA K124/GATE LIVE LAIN) × multiplier. Baseline = tier_usd × 1,0.
  Catatan jujur: counterfactual ini mengabaikan gate sizing live lain
  (retrace/depth) — itu dibaca sebagai keterbatasan, bukan keunggulan.

## SUMBER DATA (nol API baru, nol sentuhan engine.py)

* baca: logs/regime_seller_exhaustion_gt.jsonl (cand_gt + pair_gt hasil
  pairing fwd 24-72j pola K208 yang SUDAH dihitung modul GT)
* tulis: logs/regime_sizing_conviction.jsonl
  - event `size_ref`: iso, token16, symbol, mcap_usd, tier_usd, bs_ratio,
    vol_ratio, whale_net_sell, multiplier, would_size_usd, matched=BUY live
  - event `pair` : join ke pair_gt (has_signal=True) → fwd_ret NET;
    delta$ = tier_usd × fwd_ret × (multiplier − 1); baseline$ = tier_usd × fwd_ret
* implementasi: extend src/regime/seller_exhaustion_gt.py (pola K227)

## EVALUASI & VONIS (prereg — TIDAK boleh diubah setelah data masuk)

* Minimal n ≥ 20 pair (size_ref dgn fwd lengkap) per split, 2 split waktu
  blok utuh, rentang data ≥ 7 hari.
* Diterima bila SEMUA: Σdelta$ > 0 di TRAIN **dan** OOS, DAN sign-test
  p ≤ 0,05 pada blok ALL (arah konsisten, anti p-hacking gaya K211).
* Gagal salah satu → TOLAK, modul mati (1 flag), field tetap dicatat.
* Vonis TIDAK diberikan pada n kecil / rentang pendek — status "menunggu".
  Re-trial dengan angka baru = prereg BARU dari freeze baru, bukan iterasi.

## KESELAMATAN

* Log-only, fail-open (tak pernah raise), 1 flag rollback:
  `sizing_conviction_shadow_enabled=False` + restart. NOL efek ke executor.
* Tanpa posisi nyata, tanpa interaksi jurnal trade engine.
* Live pickup: ikut restart engine SOL berikutnya (elevated, butuh UAC — izin user).

## STATUS AWAL

* K228/K229 = spec gate lain di doc K227 (LP-outflow, absorption) — nomor
  K230 bebas. GT jsonl live 04/12 15:27 (4 cand_gt pertama); K211 SOL masih
  observe, K227 vonis ±2-3 minggu. Vonis K230 dievaluasi SETELAH K227
  punya vonis (bergantung field-nya).
