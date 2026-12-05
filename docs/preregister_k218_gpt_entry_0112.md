# PREREG K218 — GPT Entry Shadow (share 6b0e06ac, 01/12/2026)

Sumber: share ChatGPT `6b0e06ac-117c-83ec-8073-bb6b97ba8765` (baca penuh 01/12).
Spesifikasi share: entry hybrid 3 tahap (Accumulation → Buyer Dominance →
Breakout Confirm), Dual Engine A (5 indikator) vs B (8 indikator).

## RUANG LINGKUP (dibekukan sebelum data masuk)

* HANYA sisi ENTRY sebagai shadow counterfactual (would-buy). NOL efek keputusan.
* EXIT posisi nyata TETAP engine (K85 trail/TP/SL). Exit resep share (ladder
  10/18/30 + SL adaptif) SENGAJA tidak diuji ulang: K211 TOLAK (trail murni
  menang OOS), K214 shadow Σ -18,8pp vs live. Adu entry-only = atribusi bersih.
* Kedua engine (A & B) independen, satu feed, tidak saling meminjam sinyal.

## PEMETAAN SINYAL (share → data bot, nol API baru)

| Komponen share | Proksi bot | None → |
|---|---|---|
| Volume Ratio 1m/20m | K215 `vr_1m_20m` (baca jsonl 90s) | None (cov) |
| Buy/Sell pressure | K215 `bs_1m` | None (cov) |
| Seller exhaustion | sell_1m < sell_20m/20 AND bs_1m ≥ 1.0 | None (cov) |
| Holder growth | ctx holders_delta > 0 | None (cov) |
| Whale distribution | K212 cache: whale_exit != True | None (cov) |
| Smart money | K212 accumulation (top10 Δ ≥ +5pp) | None (cov) |
| ATR | ATR-14 bars_4h; ok jika 1% ≤ atr/close ≤ 15% | None (cov) |
| Liquidity depth | liq_usd ≥ 20.000 | None (cov) |

## TAHAP (angka dibekukan — dari share, bukan hasil tuning)

* STAGE B (PRE-ENTRY): bs_1m ≥ 1.3 AND vr_1m_20m ≥ 1.5 AND holders>0.
* STAGE C (BUY): close ≥ max(high 3 closed bar) AND bs_1m > 0.65 AND
  live_px ≤ breakout_px × 1.05 (anti-chase) AND stage B ≤ 8 bar 4h lalu.
* Stage A (watchlist) tidak dicatat terpisah (implisit di skor).
* Skor A (5 indikator, bobot share): vol 20/holder 15/bs 25/whale 25/exh 15.
* Skor B (8 indikator): vol 15/holder 10/bs 20/whale 15/exh 10/ATR 10/liq 10/SM 10.
* would-BUY hanya saat skor ≥ 70 (pre-entry sizing) atau ≥ 80 (full) DAN stage C.
  Komponen None dihitung 0 + kolom `cov` (coverage) per baris — jujur kosong.

## KONTRAK jsonl (logs/regime_gpt_entry.jsonl)

* event `stage`  : transisi fase per token (dedupe).
* event `would_buy`: engine=a/b, px=live saat confirm, stage_alloc 30/70
  (referensi $50 → $15/$35), matched=BUY engine di cycle sama.
* event `pair`   : would-buy 24-72j dipasangkan harga live → fwd_ret NET 0,9%
  (pola pairing K208); plus outcome live bila engine juga entry.

## EVALUASI & VONIS (prereg, jangan diubah setelah data masuk)

* Minimal **n ≥ 30 would-buy per engine** + rentang ≥ 7 hari.
* Split waktu blok utuh TRAIN/OOS; vonis butuh membaik di KEDUA split.
* Lolos: kept OOS PF ≥ 1,2 DAN would avg ≥ live avg di token yang sama.
  Gagal: salah satu tidak terpenuhi → TOLAK, modul dimatikan (1 flag).
* Vonis TIDAK diberikan pada n kecil / rentang pendek — status tetap "menunggu".

## KESELAMATAN

* Log-only, fail-open (tak pernah raise), 1 flag rollback:
  `gpt_entry_shadow_enabled=False` + restart. NOL efek ke executor.
* State fase kecil persist di `logs/gpt_entry_state.json` (restart-safe),
  tanpa harga posisi nyata, tanpa interaksi executor/jurnal trade engine.
