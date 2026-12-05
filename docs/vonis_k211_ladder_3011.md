# VONIS K211 — Partial-TP Ladder 10/18/30 vs Trail Murni (Fase 2)

Dibuat: 30/11/2026 · Status: **VONIS: TOLAK untuk RH; SOL belum layak vonis (observe)**
Metode: replay exit-only A/B pada path bar SAMA, freeze `_replay_freeze_k211_3011.json`
(RH, 161 pasangan; dibuat 30/11 05:1x WIB) & `_replay_freeze_k211_sol_3011.json`
(SOL, 57 pasangan). Arah delta yang dipakai, bukan $ absolut (Σ replay = arah saja,
bias close-fill — lesson replay-ab-tooling). Pembanding persis rencana: trail 10% murni.

## Hasil (envelope sama: SL -20%, tanpa TP cap; rung = beda tunggal)

RH (161 pasangan, split 2026-10-01):
| Blok | Ladder 10/18/30 (40/30/30) | Trail 10% murni | Δ(B−A) | p (sign) |
|---|---|---|---|---|
| Sep (in-sample) | +$2.227,8 | +$6.267,9 | **+$4.040,1** | 0,000 |
| Okt (OOS) | +$600,7 | +$1.979,6 | **+$1.378,9** | 0,049 |
| ALL | +$2.828,5 | +$8.247,6 | +$5.419,0 | 0,000 |

Robustness RH (semua OOS Okt, semua pro-trail murni):
- rung 15/25/40 (25/25/50): Δ +$528,6, p=0,084
- fill=close (latensi 1 bar): Δ +$280,6, p=0,148
- rung tunggal 10% (jual 30% saja): Δ +$83,5, p=0,005
- vs trail 15%: Δ +$553,3, p=0,005

SOL (57 pasangan, window 28–30/11 SAJA — 3 hari, tanpa split):
- Ladder +$3.173,9 vs trail10 +$1.090,2 → Δ −$2.083,7 pro-ladder, p=0,012

## Vonis & alasan
1. **RH: TOLAK.** Trail murni menang signifikan di KEDUA sub-periode (anti p-hacking
   prereg K208: kedua split konsisten) dan di SEMUA varian robustness — termasuk
   ladder sekecil apa pun. Mekanisme: mengunci +10% memotong tail winner; distribusi
   MFE RH bimodal (naik jauh atau mati), rung rendah = jual aset yang mau lompat.
2. **SOL: BELUM layak vonis — observe.** Arah kebalikan RH tapi window 3 hari
   (< standar 30 hari + split 15/15), dan mayor-majors JUP/JTO/RAY/PYTH beda kelas
   dari universe RH. Direvonis ulang saat n & window memenuhi standar (checkpoint
   cron), dari freeze BARU — bukan iterasi threshold pada freeze ini.
3. **Nol perubahan live.** Tidak ada flag/ladder di engine; hasil ini studi. Kalau
   suatu saat SOL lolos vonis, baru wiring dijalankan (eksisting: nol).

Reproduksi:
- RH: `tools/trail_ab_replay.py --rule ladder --trail 10 --in logs/_replay_freeze_k211_3011.json`
- SOL: sama dengan `--journal D:/bots/trenches-solana/logs/regime_journal.csv --state-glob "D:/bots/trenches-solana/logs/regime_state/*.json"`
