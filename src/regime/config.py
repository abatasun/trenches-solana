"""Regime engine config — SATU bot utuh, parameter per regime (FROZEN)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RegimeConfig:
    # [K188 27/11] network instance: default robinhood. Clone Solana mengeset
    # env TRENCHES_NETWORK=solana (RUN_SOLANA.bat) — satu sumber, mengalir ke
    # semua jalur fetch engine via cfg.network (gecko/dexscreener/gmgn).
    network: str = field(default_factory=lambda: (
        "solana" if str(__import__("os").environ.get("TRENCHES_NETWORK", "")).strip().lower() == "solana"
        else "robinhood"))

    # --- universe gate (semua regime) ---
    min_liquidity_usd: float = 5_000.0
    min_mcap_usd: float = 50_000_000.0  # utk discover_major_pools (Regime C-MAJOR)
    # --- K33/R1 (10/10): cap price-impact ENTRY (bukan liq, bukan gate distribusi) ---
    # --- K98 (14/10): KETATKAN cap 1,1% → 0,6% (amandemen K33, bukti replay baru) ---
    # Relasi: est_impact = usd/(2*liq)*100 ; ec = 0.3 + 2*est_impact.
    # Riwayat: cap 5,0% (lama) → ec sah s/d ~10,3% (52 close ec>=5% Σ−$3.150);
    # R1 10/10 turunkan ke 1,1% ⟺ ec <= 2,5%.
    # K98: dose-response monoton di 185 pasangan BUY→SELL bebas-look-ahead (ec diukur
    # saat ENTRY): ec 0-1% n=35 Σ+$3.324 PF 2,13 | 1-1,5% n=11 Σ+$907 PF 1,93 |
    # 1,5-2,5% n=42 Σ−$1.342 PF 0,74 | 2,5-4% n=38 Σ−$3.198 PF 0,51 | >4% n=59 Σ−$4.466 PF 0,46.
    # Sweep split-waktu (in-sample Sep → OOS Okt): T=1,5% = argmax Sep (Σ+$5.072 vs
    # −$1.971) dan OOS Okt juga membaik (Σ−$988 vs −$2.804, Δ+$1.816). Robust: OOS
    # datar −$706..−$988 utk T 0,8–1,5% → dipilih 1,5% (=impact 0,6%), bukan 0,8%
    # (milih pakai OOS = cherry-pick). Catatan jujur: OOS keep masih Σ negatif —
    # K98 memotong rugi (~62% entry Okt ditolak), BUKAN pembuat laba.
    # Naikkan nilai = longgarkan. Rollback = 1 konstanta (1.1) + restart.
    # Alat bukti: tools/entry_cost_ab_replay.py --rule filter (freeze 185 pasangan,
    # split 2026-10-01) | tes: tests/test_k33_impact_config.py
    max_impact_pct: float = 0.6

    # --- Regime A: EARLY DISCOVERY (umur <72j & mcap <$5M) — trenches FROZEN ---
    early_max_age_s: float = 72 * 3600.0
    early_max_mcap: float = 5_000_000.0
    early_pump_pct: float = 100.0
    early_retrace_pct: float = 30.0
    early_absorb_bars: int = 8
    early_tp_pct: tuple = (40.0, 80.0, 150.0)
    early_sl_pct: float = -25.0              # K68: -35 terlalu dalam utk age<7d (MM -88.6%)
    b_mom_entry_disabled: bool = False  # [K105 24/10 AKTIF lagi, keputusan operator] —
                                        # entry B nyala kembali; catatan risiko warisan:
                                        # RKST -100% x3 (K71b), K23 gate vol<1.0 tetap
                                        # jalan; sizing/TP ikut tier K104
    # [K239 06/12, keputusan operator] entry B_MOMENTUM di MAYOR di-blok.
    # Bukti bedah jurnal 06/12: mayor (>= $10jt) n=22 WR 45% Σ -12%; tier trail 8%
    # (K131) butuh MFE >= 9,8% utk breakeven, realita MFE median mayor +2,3% —
    # 8/8 exit trail-8% di bawah breakeven (RUGI MATEMATIS, bukan sial). Dosis-respon
    # vol_ratio DATAR (vr>=4x malah negatif) = tak ada filter yg bisa menyelamatkan.
    # Edge B terbukti di mikro: mcap<200k WR 71% Σ+133%; pasca-fix mikro +$92.
    # Posisi mayor lama tetap exit-only. Rollback: b_mayor_entry_disabled=False
    # + restart (1 flag, pola K128/K129).
    b_mayor_entry_disabled: bool = True
    b_mayor_mcap_max_usd: float = 50_000_000.0  # mayor = >= $50jt (sama dgn major_mcap_const classifier)
    # [K255a 29/12, keputusan operator] entry D_MIGRATED di MCAP MAYOR di-blok.
    # Bukti bedah jurnal Desember: D mcap entry >= $100jt n=6 Σ -$885 = 100%
    # rugi D-lane Des (D<100jt n=115 Σ -$60 breakeven). Dua mine rugFDV:
    # ZBeU8aub -$474,71 (-94,9% 7j; mcap terbaca $895jt, liq/mcap 0,21,
    # holders_delta -1) & 14HmzsV2 -$417,81 (-83,6% SL intra-bar; token mati
    # ke mcap $2.931 = FDV palsu). Keduanya lolos semua gate lain (gate OK,
    # vol ~1) — pembeda satu-satunya = mcap absurd. Split-waktu 27/11-20/12:
    # mcap>=100jt n=4 Σ +$7 (JUP) vs 21-29/12 n=2 Σ -$893 → gate murni
    # anti-rugFDV, bukan anti-momentum. Mirror K239 lane B. Posisi lama
    # exit-only. Rollback: d_mayor_entry_disabled=False + restart (1 flag).
    d_mayor_entry_disabled: bool = True
    d_mayor_mcap_max_usd: float = 100_000_000.0
    # [K128 01/11, keputusan operator] entry A_EARLY DIMATIKAN. Bukti: all-time PF
    # 0,03 (n=4 SELL Σ -$541, worst -$301); POST-gate 6 BUY / 4 SELL -$541 — hanya
    # n kecil tapi arah konsisten & lane A biaya riset besar (tranching 3 tranche).
    # Posisi lama tetap dikelola (exit-only). Rollback: a_early_entry_disabled=False
    # + restart (1 flag, pola K105/K71b).
    a_early_entry_disabled: bool = True
    # [K129 01/11, keputusan operator] entry D_MIGRATED DIMATIKAN sementara.
    # Bukti: window 29/10-01/11 lane D n=5 WR 20% PF 0,30 (Σ -22%) vs C_POSTPUMP
    # PF 1,20; mode kegagalan: entry dead-on-arrival (MFE <=+1,3% pada 3/4 loser,
    # trailing tak punya peak utk dilindungi) + 0x80baa4 nganggur 141j exit -10,7%.
    # Posisi lama tetap dikelola (exit-only); saat patch: 0 posisi D open.
    # Rollback: d_entry_disabled=False + restart (1 flag, pola K128).
    # [04/11, keputusan operator] entry D DINYALAKAN LAGI + K136 vol-gate aktif
    # (T=0,8 fail-closed) — pasangan wajib: gate menyala saat entry nyala.
    d_entry_disabled: bool = False
    # [K136 04/11] Gate vol-ratio entry D_MIGRATED (T=0,8) + fail-closed None.
    # Studi OOS split-waktu entry_ctx K99 (tools/_probe_dgate_0411.py, n=137):
    # bucket vr<0,5 = racun (n=24 WR 25% PF 0,70 -$927); T=0,8 lolos OOS di
    # KEDUA half (TRAIN -$551→+$260, TEST +$7.300→+$8.044); T=1,0 GAGAL OOS
    # (TEST −$1.896) — konsisten ablasi 08/10 yang mematikan K91 (data itu
    # pra-K99 = vol saat EXIT, bukan entry). vr KOSONG post-K99: n=23 WR 22%
    # net -$516 → fail-closed (mirror K132 kasus RYFT).
    # (Label awal K133 bertabrakan dgn K133 TP intra-bar K85 — renumber K136.)
    # [04/11, keputusan operator] AKTIF bersama pembukaan entry D (K129 dicabut).
    # Rollback: d_vol_gate=False.
    d_vol_gate: bool = True
    d_vol_gate_min: float = 0.8
    # [K137 04/11] SHADOW-VR-ENTRY C_POSTPUMP — log-only (NOL gate): catat vr
    # saat BUY C ke logs/regime_shadow_vr_entry.jsonl utk pengukuran forward
    # (K90/K110 uji vr C pakai data era campur; coverage entry_ctx C 24%).
    # Nol efek ke keputusan; analisis: tools/shadow_vr_report.py (n>=20 close).
    # Rollback: shadow_vr_entry_enabled=False + restart.
    shadow_vr_entry_enabled: bool = True
    # [K242 07/12] SHADOW FRESHPUMP-RETRACE — log-only (NOL gate): profil
    # "pump>=300%/24j + retrace h6<0 + umur 6-72j + liq>=50k" dicatat ke
    # logs/regime_shadow_freshpump.jsonl utk menguji hipotesis profil entry-able
    # (bedah 139 token radar: 85% noise, 1/139 entry-able). Lihat
    # docs/preregister_k242_freshpump_retrace_0712.md — kriteria vonis TERKUNCI.
    # Rollback: shadow_freshpump_enabled=False + restart (1 flag).
    shadow_freshpump_enabled: bool = True
    # [K217 01/12] SHADOW BE-VOL — cross-check volume Birdeye vs bar engine
    # saat BUY (semua regime). LOG-ONLY (NOL gate): append
    # logs/regime_shadow_be_vol.jsonl. Latar: vr dihitung dari bar rantai
    # gecko→gecko_ds→gmgn (K188b); Birdeye v24hUSD = pembanding independen
    # (key .env, jalur K216). Uji OOS split-waktu setelah n>=20 ber-rasio,
    # baru dipertimbangkan jadi gate. Rollback: shadow_be_vol_enabled=False
    # + restart (1 flag).
    shadow_be_vol_enabled: bool = True
    # [K138 04/11] exit-on-flip B→C — posisi warisan B_MOMENTUM di-exit penuh
    # di bar pertama setelah handover ke C (fill = harga observasi). Bukti OOS
    # _probe_bflip_0411.py (n=22): aktual -$1.007 vs +$192 (delta +$1.199),
    # menang 16/22, konsisten dua half; versi bersyarat lebih buruk (-$536)
    # → tanpa syarat. Rollback: b_exit_on_flip=False + restart.
    b_exit_on_flip: bool = True
    # [K139 04/11] SHADOW-IND-ENTRY — log-only: RSI-14 + price-change + vol_ratio
    # saat BUY (semua regime) ke logs/regime_shadow_ind_entry.jsonl. Murni dari
    # bars_4h (nol API baru), nol efek ke keputusan. Dataset utk validasi OOS
    # LOKAL threshold kombi (RSI 55-68 / PC +1..+5 / vr>=2 dari teori ChatGPT
    # TIDAK menunjukkan edge di uji retro n=38; di B winner RSI med 79 vs 53).
    # Rollback: shadow_ind_entry_enabled=False + restart.
    shadow_ind_entry_enabled: bool = True
    # [K140 04/11] SHADOW-BS-ENTRY — async fetch buy/sell txns DexScreener utk
    # BUY muda (≤90 menit, 1 per cycle, TIDAK blocking entry) → logs/
    # regime_shadow_bs_entry.jsonl (bs_m5/m15/h1 + liq). Log-only, fail-open.
    # Latar retro 04/11: backfill tak mungkin (window rolling ≤24j, median age
    # close 524j) → snapshot hanya valid di momen entry; threshold ChatGPT
    # "≥1,5" UNTESTED menunggu data forward. Rollback: flag=False + restart.
    shadow_bs_entry_enabled: bool = True
    # [K143 04/11] SHADOW-IND-EXIT — log-only per BAR utk posisi open (semua
    # regime): RSI-14 + PC1/PC3 + vol_ratio (dari bars_4h) + bs-ratio DexScreener
    # (pacing >=6s, reuse fetcher K140) → logs/regime_shadow_ind_exit.jsonl.
    # Dataset FORWARD kandidat exit/TP signal-flip (counterfactual offline).
    # NOL efek keputusan. Rollback: shadow_ind_exit_enabled=False + restart.
    shadow_ind_exit_enabled: bool = True
    # --- [K184 16/11] FLOW-SNAPSHOT di row ind-exit (log-only, NOL gate) ---
    # Latar: tweet @magersih poin 2&4 — exit pakai flow/volume bukan price:
    # netbuy→net-sell flip + vol menyusut = distribusi. K143 bs_* (tx-count)
    # buta USD → kolom baru dari respons DS YANG SAMA (nol call ekstra, pola
    # K153): buys_*/sells_*/vol_*/chg_*/ds_flow (vol_m15/vol_m15+vol_h1),
    # aktif bila shadow_vol_snapshot_enabled=True. sm_sells/sm_usd dibaca
    # dari cache logs/gmgn_signals.jsonl (kind=sm_exit, >=3 SM jual token
    # sama) — NOL call GMGN baru; cache dikisi sweep gmgn run_all terpisah.
    # NOL efek keputusan. Rollback: shadow_ind_exit_flow_enabled=False +
    # restart (1 flag; row kembali bentuk K143 murni).
    shadow_ind_exit_flow_enabled: bool = True
    # [K218 01/12] SHADOW GPT-ENTRY (share 6b0e06ac) — would-buy counterfactual
    # dual engine A(5)/B(8) indikator, entry-only (exit resep share TIDAK diuji:
    # K211 TOLAK + K214 kalah). Log-only, nol gate. Prereg:
    # docs/preregister_k218_gpt_entry_0112.md. Nol API baru (baca jsonl K215 +
    # cache K212 + bars engine). Rollback: gpt_entry_shadow_enabled=False +
    # restart (1 flag).
    # [K225 01/12] Perluasan coverage: observe dipindah dari loop K85 (3 posisi)
    # ke loop scan tiered (semua token) dgn pre-filter murah (breakout + liq +
    # holders). Kandidat lolos pre-filter masuk pool round-robin K215 (FIFO cap
    # K225_POOL_CAP) supaya VR mikro terukur di token kandidat, bukan cuma
    # posisi open. Nol gate, log-only, 1 flag rollback (k225_scan_hook=False).
    gpt_entry_shadow_enabled: bool = True
    # [K225 01/12] pre-filter murah di scan loop utk kandidat K218 (semua wajib
    # True agar token diregistrasi ke pool VR): breakout 3-bar + liq >= min +
    # holders_delta > 0. None = lolos (fail-open, coverage dulu — vonis tetap
    # dijaga kolom cov di jsonl).
    k225_scan_hook: bool = True
    k225_pool_cap: int = 6
    k225_liq_min_usd: float = 20_000.0
    # [K130 01/11, keputusan operator] Guard re-entry D pasca-exit PROFIT:
    # blokir BUY D bila token sama exit >=0 dalam 12j terakhir (mirror K123-C,
    # ambang 12j = COOLDOWN_D_S). OOS split-waktu (01/11, metode median-ts K123):
    # set-terblokir n=4 SEMUA rugi (S1 -26,2% / S2 -12,2%, kedua sisi negatif =
    # gate menguntungkan). Kasus pemicu: 0x30de7a TP +9,8% 31/10 12:51 → re-entry
    # 01/11 00:48 (gap 12,0j) -6,9%. Bukti K11 tak terganggu: PONS re-entry
    # profit gap >=17,4j. after_MINUS tetap di K11 (profit entry justru
    # profitable: n=39 PF 1,63 — TIDAK diblok). Rollback: reentry_d_profit_guard
    # =False + restart (1 flag).
    reentry_d_profit_guard: bool = True
    k68_enabled: bool = True        # K71c: flip-on SETELAH evaluasi #2 OK
    k68_fast_peak_bars: int = 2      # peak <=2 bar = fast pump
    k68_fast_trail_pct: float = 8.0  # trailing agresif utk fast peak (dari 15)   # K71b: B_MOM exit-only (RKST -100% x3)

    # --- Regime B: MOMENTUM CONTINUATION (prioritas #2 mage, bab 24) ---
    mom_close_near_peak_pct: float = 90.0     # close > peak*90%
    mom_vol_expand: float = 1.2              # vol 3 bar > avg*1.2
    mom_liq_rising_bars: int = 2             # liq naik 2 bar berturut
    # K-P3 (13/10): 15→10. A/B replay path-sama OOS (tools/trail_ab_replay.py, freeze
    # logs/_replay_freeze_konsol13.json, n=174): trail 10% vs 15% ALL Δ+$8.530 p=0,000
    # (Sep +6.177 / Okt +2.353), tetap menang walau fill=close (Δ+3.846 p=0,003).
    # Laporan: logs/archive/oos_ab_test_wr_pf_20261013.md. Rollback = 1 konstanta + restart.
    mom_trail_pct: float = 10.0              # trailing stop 10% dari peak-after-entry
    mom_sl_pct: float = -15.0                # hard SL
    mom_max_hold_bars: int = 84              # 14 hari (bar 4h)

    # --- Regime C: POST-PUMP (param per kelas mcap; backtest 31/08) ---
    c_major_mcap: float = 50_000_000.0
    c_micro_pump: float = 100.0
    c_micro_retrace: float = 30.0
    c_micro_tp: float = 40.0
    c_micro_sl: float = -35.0
    c_major_pump: float = 30.0
    c_major_retrace: float = 15.0
    c_major_tp: float = 15.0
    c_major_sl: float = -15.0
    c_absorb_bars: int = 3                   # bar 4h
    c_max_hold_bars: int = 24                # K71c: 4 hari (was 42/7d — floating terbukti merah -6.7% avg)
    # K45: cut-loss dini — posisi C yang setelah 2 bar belum pernah +10% → exit -12%.
    # [D3 09/10] Klaim lama "hemat cut dini ~$3.220" sudah MATI — basisnya LABEL, bukan fill.
    # Ablasi fill-based: Σ(fill − label) famili stop = −$1.095 → cut ≈ SL yang ia cegah (K13b).
    # Yang bocor bukan gate-nya tapi LATENSI deteksi (cut hanya dievaluasi di on_bar 4 jam →
    # fill sudah pergi). JANGAN disable; latensi diukur forward oleh tools/shadow_latency_probe.py.
    c_cutloss_bars: int = 2                 # umur minimum sebelum evaluasi
    c_cutloss_mfe_pct: float = 10.0         # MFE threshold: belum pernah +10%
    c_cutloss_exit_pct: float = 12.0        # exit di -12% (bukan tunggu SL -35%)
    # K89 (26/09): mcap gate entry C — journal Sept n=312: mcap <$164K WR 14% (-$16.7K),
    # $170K-1M WR 31% (breakeven), >$1M WR 47% (+$5.4K). Gate $500K = buffer di atas
    # band bocor; hanya blok entry BARU, posisi terbuka tetap dikelola.
    # [K108 24/10, keputusan operator] gate DIMATIKAN (0.0 = selalu lolos):
    # lane C dinyalakan lagi via K105 dgn mitigasi tier K104 (band <$500K kini
    # sizing $100, bukan $1.000 era data Sept) + K90 + K37. Rollback: balikkan
    # ke 500_000.0 + restart.
    c_entry_min_mcap: float = 0.0

    # --- [K122 25/10] FLOOR MCAP GLOBAL + SIZING BERBASIS KEDALAMAN POOL ---
    # Bukti jurnal live (25/10, 538 SELL bersih, artefak K13 dibuang, pairing FIFO):
    # 1) mcap <200k = satu-satunya kohort rugi KONSISTEN di kedua sisi split-waktu
    #    OOS (TRAIN PF 0,60 neto -11.503 n=124 || TEST PF 0,50 neto -5.869 n=124)
    #    + cost 9,16% (vs 1,25% di mcap >3M). Floor 500k membuang -12.631 bruto
    #    historis; kohort 200-500k yang ikut terbuang = breakeven stabil
    #    (TRAIN PF 1,06 / TEST PF 1,06) → aman dibuang demi menghapus kohort <200k.
    # 2) Sizing ∝ depth: K33 sekarang MENOLAK entry bila impact est > cap
    #    (data loss). K122 mengganti tolak-mentat dgn RESIZE: size turun ke
    #    usd_max = liq * 2 * max_impact_pct / 100 (impact est = usd/(2*liq) tetap
    #    <= cap) — entry tetap jalan dgn size aman, bukan hilang.
    # Flag: mcap_floor_all_regimes=False → gate no-op; depth_sizing_enabled=False
    # → K33 kembali tolak-mentat. Rollback: 2 flag + restart (juga bak_k122).
    # [K202 28/11, eksperimen operator 3-7 hari] floor DIMATIKAN (False) —
    # ukur hasil tanpa gate floor + tanpa gate dump global (lihat market_dump_
    # gate_enabled). ROLLBACK: True + restart (backup .bak_k202_20261128).
    mcap_floor_all_regimes: bool = False
    mcap_floor_usd: float = 500_000.0
    depth_sizing_enabled: bool = True
    # [K202 28/11, eksperimen operator 3-7 hari] gate dump global (K11(ii),
    # BUY di-pause saat global mcap 24h < MARKET_DUMP_PCT) DIMATIKAN — dievaluasi
    # bareng floor K122. Shadow mkt-blocked/ bcflip tetap mencatat (log-only).
    # ROLLBACK: True + restart.
    market_dump_gate_enabled: bool = False
    # K109 (24/10, keputusan operator): guard C di-port ke SEMUA regime.
    # night_gate_all_regimes  → blok entry jam malam 22-07 B/D/A juga (dulu C saja)
    # fomo_band_all_regimes   → band Δholders [-100,+100] B/D/A juga (dulu C saja)
    # Rollback per-guard: balikkan flag ke False + restart.
    night_gate_all_regimes: bool = True
    # [K209 30/11, keputusan operator] fomo band K37/K44 DIMATIKAN di kedua chain
    # (RH + SOL) — gate memakan snapshot holders_delta STALE (nilai Δ identik
    # berhari-hari: NVDA +3221 26-30/11, SPCX +453, dst). Rollback: True + restart.
    fomo_band_all_regimes: bool = False
    # [K209 30/11] MASTER SWITCH fomo band (termasuk C_POSTPUMP — flag band di
    # atas hanya mengatur B/D/A). False = gate fomo no-op TOTAL di chain ini.
    # Rollback: True + restart.
    fomo_band_enabled: bool = False
    # [K146 05/11] Fail-closed band fomo utk lane D SAJA: Δholders KOSONG → entry
    # D ditolak (B/C/A tetap fail-open). Bukti kohort dh-kosong eksekusi riil
    # post-K99 (usd riil KOREKSI, split median-ts per lane): D S1 n=57 -$1.090 &
    # S2 n=55 -$2.035 → OOS-positif kedua sisi (total D -$3.124). B (n=6, S2
    # +$9) & C (n=14, S2 +$358) TIDAK OOS-positif + coverage Δh rendah (B 50%
    # kosong, C 28% post-K109) → tetap fail-open; upgrade menyusul bila coverage
    # holders naik / n cukup. Rollback: fomo_band_fail_closed_d=False + restart.
    # [K209 30/11] fail-closed D ikut dimatikan — basis OOS-nya Δholders yang
    # sama-stale-nya (K146). Rollback: True + restart.

    # [K209 30/11] SELLER EXHAUSTION & BUYER DOMINANCE (shadow, ENTRY-ONLY)
    # — PORT ke SOL (modul identik RH K208, prereg sama: docs/preregister_
    # k208_exhaustion_2911.md di repo RH). Output: logs/regime_seller_
    # exhaustion.jsonl. NOL efek keputusan. Rollback: flag False + restart.
    seller_exhaustion_enabled: bool = True
    # [K215 30/11] window volume mikro 1m/20m (VR share ChatGPT) per posisi
    # open — tick K85 round-robin 1 posisi/tick, reuse GT /trades K155 (nol
    # API baru). Output: logs/regime_vol_windows.jsonl. Log-only, nol gate.
    # Rollback: vol_windows_enabled=False + restart (1 flag).
    vol_windows_enabled: bool = True
    # [K214 30/11] adaptive exit shadow — SL dinamis + emergency exit
    # distribusi ala share ChatGPT (prereg K214 di repo RH: docs/
    # preregister_k214_adaptive_sl_3011.md). Log-only, nol gate. Output:
    # logs/regime_adaptive_exit.jsonl. Rollback: flag False + restart.
    adaptive_exit_shadow_enabled: bool = True
    # [K210 30/11, Fase-1 plan] exit-ctx snapshot 5 indikator artikel di setiap
    # posisi open (mfe/vol_ratio/mcap+liq/holders+Δ3/lower_highs/up2) →
    # logs/regime_exit_context.jsonl, event "open" per BUY sukses. Log-only,
    # fail-open, NOL gate. Rollback: False + restart.
    exit_context_enabled: bool = True
    # [K212 30/11, Fase-3 plan] whale top-10 delta shadow (log-only, nol gate) —
    # delta top10_holder_rate antar-snapshot (cache TTL 6j, umur dicatat) →
    # sinyal whale_exit/accumulation utk kajian tiered dynamic SL. Output:
    # logs/regime_whale_top10.jsonl. NOL efek keputusan. Rollback: False + restart.
    whale_top10_enabled: bool = True
    fomo_band_fail_closed_d: bool = False
    # K45 cut-loss dini (exit -12% bila 2 bar belum +10%) — [K109] True = berlaku
    # juga di B & D (A_EARLY dikecualikan: guard umur<72j + tranching E1-E3 milik A).
    cutloss_all_regimes: bool = True
    # [K112 24/10, keputusan operator] cut-loss dini DIMATIKAN DULU di SEMUA regime
    # (C asli + port B/D). Risiko yang dipedulikan: D punya winner lambat (R3+
    # +$4.9k, median -10% = MFE lama di bawah +10% sebelum jalan) → cut -12% bisa
    # memotongnya. `cutloss_all_regimes` tetap utk cakupan saat diaktifkan lagi.
    # Rollback: cutloss_enabled=True + restart.
    # K112: cut-loss dini K45 dimatikan semua regime (keputusan operator 24/10) —
    # jalur tetap diuji via dataclasses.replace(cutloss_enabled=True).
    cutloss_enabled: bool = False
    # [K123 26/10] Guard re-entry C_POSTPUMP: blokir BUY token yg run exit-minus
    # >=2 beruntun & exit terakhir <12j (mirror K11-D). OOS split-waktu (median
    # entry C 12/09): set-terblokir S1 -1.309$ & S2 -392$ (kedua sisi menguntung-
    # kan); R=1 GAGAL OOS (S2 +1.791$) → run_min=2. Kasus pemicu 0x985ff6 6x
    # entry 34j (1W/5L). Rollback: reentry_c_guard=False + restart.
    reentry_c_guard: bool = True
    # [K124 26/10] SOFT GATE RETRACE lane C: retrace <65% → size ×0,5 tier
    # (RESIZE, bukan blok). OOS split 12/09 (usd riil): S1 +2.054$/S2 +2.571$;
    # Sept +5.242$; Okt -617$ (n=12, winner dangkal — diterima). Studi: 23%
    # entry lane C MFE<=0 (-$16.6k), kohort retrace<65% penyumbang terbesar.
    # Rollback: retrace_soft_gate=False + restart (1 flag).
    retrace_soft_gate: bool = True
    retrace_soft_thr: float = 65.0
    # [K114 24/10] Anti-grind-down entry (kasus NMD 0xedb515): detektor distribusi
    # bab 13 (lower-high rising-edge) gugur utk pola rejection BERUNTUN — 4 bar
    # rejection streak dihitung 1 episode → entry tetap jalan di tengah grind-down.
    # Dua guard di PostPumpStrategy (bekerja saat gate C lain lolos):
    #   (a) reject_streak_latch  : reject (close < 97% high) N bar beruntun → blok
    #       entry saat kondisi masih aktif (di-latch; release saat bar sehat close
    #       >= 97% high muncul).
    #   (b) dump_guard           : bar terakhir = dump-bar (close < 78% high) DAN
    #       masih under rally-high → blok entry 1 bar.
    # Flag induk k114_grind_gate: False = no-op penuh (rollback 1 flag + restart).
    k114_grind_gate: bool = False
    k114_reject_streak_bars: int = 4      # min rejection dalam window
    k114_window_bars: int = 6             # window sliding rejection (bar 4h)
    k114_dump_close_high_ratio: float = 0.78  # close/high < rasio → dump-bar
    k114_reject_close_high_ratio: float = 0.97  # batas rejection (sinkron bab 13)
    k114_under_rally_ratio: float = 0.995  # rejection (a) wajib under rally-high (bab 13)
    k114_reclaim_ratio: float = 0.995     # close >= prev-high × rasio = mini-flip
    k114_dump_fresh_bars: int = 2         # dump-bar dalam N bar (4j) terakhir → blok
    # K30 (04/09): swap exit style — hasil A/B counterfactual MFE:
    # C: TP+40 fixed -\$1.781 vs trailing 20% +\$3.960 (n=60, MFE-based, discounted)
    # B: 0 TP hit, trailing saja -\$646 → tambah TP +30% (sim +\$724)
    # D: TP +40% opsional (sim +\$1.100) — trailing tetap
    c_trail_pct: float = 10.0              # K-P3 13/10: 15→10 (A/B OOS C Sep Δ+5.367 p=0,000; lane C kini shadow-only)  # K42: 20→15 (sim 187 trade: C +$502 vs +$292)
    c_tp_keep: float = 40.0                # C TP tetap: high >= tp → exit (lompatan cepat)
    mom_tp_pct: float = 30.0               # B TP +30% fixed (mengunci satu-bar pump)
    d_tp_pct: float = 40.0                 # D TP +40% fixed (trailing tetap)

    # --- Regime D: MIGRATED (launchpad→AMM, demand bertahan) ---
    d_demand_hold_bars: int = 3              # close > migration*0.95, vol tidak collapse
    d_trail_pct: float = 10.0                # K-P3 13/10: 15→10 (ALL Δ+$8.530 p=0,000; D Okt n=56 $-647→+$1.405)  # K-P2 09/10: 20→15 (D Sep p=0,008 / Okt p=0,029)
    # --- [PRE-REGISTER 25/11] Promosi TR8 shadow-exit → lane D ---
    # docs/preregister_tr8_lane_d_2511.md (definisi & kriteria terkunci).
    # True = lane D pakai trail 8% (dari 10%). HANYA lane D; C/B/DEAD tidak
    # berubah. Rollback: flag False + restart (1 flag).
    # Evaluasi pasca-promosi: n>=30 close lane D, med TRAIL > -2,3% & Σ net >= 0.
    # [FLIP 25/11, keputusan operator "ya terserah"] P1-P3 prasyarat selesai,
    # OOS konsisten (TRAIN +2,4pp / OOS +0,9pp) → ON. Rollback: False + restart.
    d_trail8_promoted: bool = True
    d_sl_pct: float = -20.0
    # --- [C 07/10] K97: gate basis ENTRY vs harga PASAR (DexScreener) ---
    gate_entry_enforce: bool = False   # False = SHADOW (catat saja, entry tetap jalan)
    gate_dev_pct: float = 5.0          # ambang |dev| basis vs pool bot (%)
    # --- [A 07/10] LANE SHADOW C_POSTPUMP ---
    # True = entry C TIDAK dieksekusi; posisinya tetap dilacak di lane terpisah
    # (state field `shadow_pos` + logs/regime_shadow_journal.csv) supaya ledger
    # yang dieksekusi bersih (D-only) sementara data C tetap terkumpul.
    # Rollback: set False + restart (satu flag).
    c_entry_disabled: bool = True  # [K224 01/12 keputusan operator] entry C MATI di
                                   # instance SOL (beda dgn RH!): bukti 27/11-01/12
                                   # n=117 Σ -$176, MFE med 6,8% < kebutuhan 13,5%.
                                   # Shadow tetap jalan (guard K224 di engine menulis
                                   # shadow_pos) → data C terkumpul tanpa eksekusi.
                                   # Rollback: False + restart (satu flag, pola K128).
    d_max_hold_bars: int = 84                # 14 hari

    # --- eksekusi ---
    capital_usd: float = 1_000.0
    # K82 (18/09): sizing framework — parameter siap, NILAI TIDAK DIUBAH.
    # Sizing/max-open tuning DITUNDA sampai ≥1 minggu data post-K81
    # (jangan optimasi 2 variabel sekaligus dgn data pre-K81).
    max_open_positions: int = 30            # batas posisi paralel (belum di-enforce sebelumnya!)
    sizing_mode: str = "flat"               # "flat" | "compound" (compound = hasil di-rollover)
    sizing_min_capital: float = 1_000.0     # saldo minimum utk entry baru (mode compound)
    # K85 (18/09): real-time SL watch — cek harga open positions antar-bar.
    # Celah intra-bar crash: 39 posisi (10.8%) loss > SL, -$17.5K vs -$11.6K
    # kalau SL tepat → +$5.991. Interval 180s (hemat API, cukup cepat vs crash).
    # K85c (13/10): 180 → 90 s. Alasan BERBASIS PENGUKURAN, bukan teori:
    #   tools/kp4_realisasi.py (n=97 exit) → drift fill-vs-level jalur K85
    #   med −4,52% (TRAIL) / −23,08% (SL), Σ biaya +5,47k$ = biaya JEDA POLL,
    #   sedangkan jalur bar (K-P4) 0,00%. Jadi knob paling murah = perpendek jeda.
    #   Risiko dipra-cek: DexScreener 429 = 1 baris dari 38.434 baris log; beban
    #   watcher 41 posisi/90 s ≈ 27 req/menit vs plafon ~300/menit (≈9%).
    #   Tidak adaptif (satu variabel saja) + fail-closed: fetch gagal → lewati
    #   cycle, posisi TIDAK diexit paksa.
    k85_watch_interval_s: float = 90.0
    # --- [K133 04/11] TP intra-bar di watcher K85 (penutup celah latensi TP) ---
    # TP lama hanya terpicu jalur bar 4j / K13b (konfirmasi 2-cycle); pump
    # satu-bar sering fade sebelum bar tutup (SPY/SPCX 28-29/10: MFE +23-24%
    # tapi fill TP -2.0/-0.3%). K133: poll 90s cek TP juga, fill DI LEVEL TP
    # (selaras K-P4) + guard likuiditas proceeds <= exit_liq_cap_pct x liq.
    # Rollback: False + restart (1 flag). Label jurnal baru: TP_LIVE.
    k85_tp_live_enabled: bool = True
    # --- [K134 04/11] NOMFE live — posisi mati (bars>=2, MFE<10%) dikeluarkan ---
    # Promosi aturan shadow (3 minggu) dgn bukti forward terbaik: lot-weighted
    # +$2.124 (29/36), OOS TRAIN +$868 (14/18) / OOS +$1.256 (15/18) — tanda
    # sama. Exit di loop K85, fill harga live; SL/TP tetap di atasnya.
    # Ambang MFE & bars memakai shadow_exit_nomfe_pct (10%) & bars>=2 (1:1
    # dgn definisi yang diukur). Rollback: False + restart (1 flag).
    nomfe_live_enabled: bool = True
    interval_s: float = 4 * 3600.0           # bar 4h
    geckoterminal_base: str = "https://api.geckoterminal.com/api/v2"

    # --- [C3 10/10] shadow harga on-chain (BACA-SAJA, nol gate) ---
    # Mengisi kolom aditif jurnal (px_onchain/dev_onchain_pct/dev_usd_pct/
    # onchain_kind/onchain_block/onchain_hash/onchain_verdict) + append
    # logs/regime_onchain_shadow.jsonl. Rollback: set False + restart (1 flag).
    # Jatah waktu/siklus dibatasi supaya loop trading tak pernah tersandera RPC.
    shadow_onchain_enabled: bool = True
    shadow_onchain_budget_s: float = 30.0     # total detik baca RPC per siklus
    shadow_onchain_ttl_s: float = 900.0       # umur sampel yg masih boleh ditempel ke jurnal
    shadow_onchain_timeout_s: float = 6.0     # timeout per HTTP RPC
    shadow_onchain_token_meta: str = ""       # path cache decimals/symbol ("" = default)

    # --- [C4 10/10] kedalaman/impact dari replay log `Swap` (BACA-SAJA, nol gate) ---
    # Aditif ke logs/regime_onchain_shadow.jsonl saja (skema jurnal TIDAK berubah).
    # Default False: wajib restart untuk menyalakan. Rollback: False + restart.
    shadow_depth_enabled: bool = True          # [C4 10/10 AKTIF: restart utk aktif]

    # --- [SHADOW-EXIT 13/10] bayangan aturan exit alternatif (LOG-ONLY, nol gate) ---
    # Menulis logs/regime_shadow_exit.jsonl: baris "would-exit" saat kandidat aturan
    # terpicu (LQ=likuiditas ambruk, TR8/TR10/TR12=trailing lebih rapat, NOMFE=posisi mati).
    # TIDAK mengubah keputusan trading. Rollback: False + restart (1 flag).
    # Analisis: tools/shadow_exit_report.py (join dgn jurnal, OOS split-waktu).
    shadow_exit_enabled: bool = True
    shadow_exit_lq_thr: float = 0.60           # liq_now/liq_awal ≤ ini → kandidat keluar
    shadow_exit_trails: tuple = (6.0, 8.0, 10.0, 12.0)  # [K131 04/11] +6: calon tier besar
    shadow_exit_nomfe_pct: float = 10.0        # bars≥2 & MFE < ini → kandidat keluar
    # [K156 07/11] guard umur TR dgn scope per-trail (bukti replay, bukan teori):
    # pairing shadow→SELL nyata 07/11 (tools/_probe_tr10_deep.py +
    # _replay_k156_guard.py, 228 trigger dedup, 195 paired):
    #   * guard TR*-luas DITOLAK replay — membuang +$333 flat positif
    #     (TR8 bars=0 n=18 Σ+$321 & TR12 bars=0 +$36 ikut tersapu);
    #   * scope final: trail dgn umur < shadow_exit_tr_min_bars di
    #     shadow_exit_tr_min_bars_trails (default TR10 SAJA: bars=0 n=18
    #     Σflat −$25 = satu-satunya bucket bars negatif; memuat kasus
    #     EARLY-RUNNER terburuk 30/10 0xd086f8 would +2,7% vs live +16,4%
    #     = −$138 flat / −$69 lot $500).
    # Nilai utama: bersihkan dataset forward TR10 dari trigger bar-entry
    # (dataset ini jalur promosi NOMFE live K134 → polusi = risiko promosi
    # salah) + hapus kelas EARLY-RUNNER. bars None tetap dicatat (fail-open,
    # log-only). Shadow → trigger bars=0 tersupres bisa picu lagi di bar
    # berikutnya (dedupe key belum terisi) — nilai tersupres BUKAN hilang
    # permanen, kecuali posisi sudah exit.
    # Rollback: shadow_exit_tr_min_bars=0 ATAU shadow_exit_tr_min_bars_trails=()
    # + restart (1 flag).
    shadow_exit_tr_min_bars: int = 1
    shadow_exit_tr_min_bars_trails: tuple = (10.0,)
    # [K104c 23/10] shadow band TP per kelas mcap entry (evaluasi operator "MC besar
    # = TP sempit"): tier TP % dari sizing_tiers diuji sbg TRIGGER shadow — saat
    # peak posisi menyentuh level TP tier, catat "would-exit" ke jsonl (LOG-ONLY).
    # Nol gate. Analisis: bandingkan would-exit TP-tier vs exit nyata (recovery-set
    # + fill drift) sebelum keputusan pasang. Rollback: tuple kosong () + restart.
    shadow_tp_tiers: tuple = (5.0, 15.0, 30.0)  # % TP uji utk kelas mcap sesuai sizing_tiers

    # --- [K104 23/10] TIER SIZING + TP per kelas mcap entry (keputusan operator) ---
    # Prinsip: mcap kecil = size kecil; mcap besar = size besar, TP makin sempit.
    # Bukti jurnal (23/10, _konsol_regime_sizing2_out.txt, 526 pasang, realized-basis,
    # sign-stable IS+OOS): tier sizing memangkas rugi -6.9k -> -3.8k tanpa ubah exit.
    # Buckets didefinisikan AMBANG BAWAH: mcap < ambang pertama = TIDAK entry (NOTE).
    # tier  = size posisi;  tp = TP fixed % (menimpa TP default regime SEMUA regime,
    # termasuk A_EARLY — K104b 23/10 keputusan operator; tangga 40/80/150 A tinggal
    # untuk sizing tranching). sl/trail/max_bars TETAP dari regime.
    # Rollback: sizing_tier_enabled=False + restart (1 flag, perilaku kembali flat
    # $1.000 & TP regime lama; jurnal entry_usd tetap ada, diisi capital_usd).
    sizing_tier_enabled: bool = True
    sizing_tiers: tuple = (
        (10_000.0,     50.0,  40.0),   # mcap >= $10k   : $50,    TP +40%  [K142 04/11]
        (100_000.0,   100.0,  20.0),   # mcap >= $100k  : $100,   TP +20%
        (1_000_000.0,  500.0,  10.0),   # mcap >= $1M    : $500,   TP +10%
        (10_000_000.0, 500.0,  5.0),  # mcap >= $10M   : $500,  TP +5% [K226 04/12: 1000→500 — tier $1k bocor Σ-312$ PF 0,74 (paruh-2 window PF 0,33); rollback: nilai lama 1000.0]
    )

    # --- [K131 04/11] TRAIL TIER per mcap entry (opsi a; bukti = shadow FORWARD) ---
    # Pelajaran RYFT/STONK 01-04/11: lot $10.000 (tier mcap >= $10M) kena trailing
    # lane 10% dari peak saat TP tier +5% tak tersentuh (RYFT MFE +1,14%; STONK
    # MFE +4,98%) = dua loss terbesar 7 hari (net -$936/-$571 = 97% rugi 7d).
    # RR asimetris: TP +5% vs trail -10%. BUKTI FORWARD (bukan backtest MFE):
    # shadow exit lane (logs/regime_shadow_exit.jsonl, log-only sejak 13/10) —
    # TR8 n=64 matched, lot-weighted +$1.861, menang 53/64 vs exit nyata; OOS
    # split 20/10: TRAIN +$1.274 (27/32) & OOS +$587 (26/32) — tanda SAMA.
    # Downside terukur: 11/64 lebih buruk, worst -$111 (lot $1.000), tak satu
    # Mekanik: posisi BARU dgn mcap entry >= ambang memakai trail_tier_pct (pin
    # tier_trail_pinned=True); restore/posisi lama tanpa pin ikut DISSELARASKAN
    # (preseden K104b) — posisi ber-pin tidak ditimpa. Rollback:
    # trail_tier_enabled=False + restart (1 flag) — trail kembali ke lane cfg.
    trail_tier_enabled: bool = True
    trail_tier_min_mcap: float = 10_000_000.0
    trail_tier_pct: float = 8.0

    # --- [K113 24/10] arm mcap gate K23 DIMATIKAN (keputusan operator) ---
    # Alasan: jaring risiko kini berlapis — sizing tier K104 (mcap kecil = size
    # $10) + TP tier + SL regime (-15/-20/-35%). Gate mcap B lama membuang
    # signal mcap < $5M sebelum sizing sempat bekerja (keputusan K23 dulu
    # flat $1.000 → rugpull $1 -100% x2; kini size mikro otomatis).
    # Arm vol_ratio K23 (8/8 loss, kasus 0x714442) TETAP ON — tak berhubungan
    # dgn sizing. Rollback: b_quality_mcap_gate=True + restart (1 flag).
    b_quality_mcap_gate: bool = False
    # --- [K132 04/11] fail-closed vol_ratio KOSONG di gate B quality ---
    # Pelajaran RYFT 04/11: entry $10.000 lolos TANPA konfirmasi volume
    # (gate lama: None = lolos) → exit -9,1% (-$913). Bucket vr-kosong
    # all-time -$742 WR 11%; OOS -$913 kolateral $0 (n=1, 'menjanjikan' —
    # dipasang sbg perbaikan INTEGRITAS, bukan alpha). Rollback: False +
    # restart (1 flag).
    b_vol_none_gate: bool = True
    # --- [K144 04/11] SHADOW BVR-BLOCKED lane B (log-only, NOL gate) ---
    # Kajian OOS 04/11: counterfactual gate B vr<1,0 mustahil dari historis
    # (0/92 token terblok masih punya kline/state — survivorship; realized
    # n=4 < ambang 20). Catat tiap kandidat BUY B yang di-blok ke
    # logs/regime_shadow_bvr_blocked.jsonl utk pengukuran FORWARD.
    # Nol efek ke keputusan. Rollback: shadow_bvr_blocked_enabled=False.
    shadow_bvr_blocked_enabled: bool = True
    # --- [K149 07/11] BVR rows + snapshot buy/sell DexScreener (log-only) ---
    # Tiap kandidat BUY B di-blok B-quality kini fetch txns DS INLINE (bs_m5/
    # m15/h1 + liq) supaya counterfactual BVR bisa dibedakan: terblok vr<1,0
    # tapi masih buy-dominated = gate buang peluang; sell-dominated = gate
    # benar. Reuse fetcher K140, pacing >=3s, fail-open. NOL efek keputusan.
    # Rollback: shadow_bvr_bs_enabled=False (1 flag; bvr tetap jalan tanpa bs).
    shadow_bvr_bs_enabled: bool = True
    # --- [K153 07/11] SNAPSHOT VOLUME USD + priceChange di row shadow (log-only) ---
    # Kasus VOLT 07/11: tx-count buy-dominated (h1 23:3) tapi harga -4% = whale
    # distribusi (sell USD besar, buy tx kecil banyak) — tx-count buta ke ini.
    # Bila True: row shadow_bs_entry & shadow_bvr_blocked bawa vol_m5/m15/h1
    # (volume USD DS) + chg_m5/m15/h1 dari respons yang SAMA (nol call ekstra).
    # NOL efek keputusan. Rollback: shadow_vol_snapshot_enabled=False + restart
    # (1 flag; row kembali bentuk K149 tanpa key vol_*/chg_*).
    shadow_vol_snapshot_enabled: bool = True
    # --- [K157 09/11] SHADOW B/C-FLIP terhadap dump global (log-only, NOL gate) ---
    # Hipotesis operator: dump -> buka C & tutup B; pump -> tutup C & buka B.
    # Uji counterfactual: B sinyal READY saat dump dicatat "would-enter-B-saat-dump";
    # C sinyal READY saat pasar OK dicatat "would-enter-C-saat-pump".
    # File: logs/regime_shadow_bcflip.jsonl. Laporan: shadow_blocked_report.py (extend).
    # Rollback: shadow_bcflip_enabled=False + restart (1 flag).
    shadow_bcflip_enabled: bool = True
    # --- [K148 06/11] SHADOW MARKET-BLOCKED (log-only, NOL gate) ---
    # Permintaan operator: ukur biaya/opportunity-cost gate market-dump K11(ii)
    # tanpa mematikan gate (mematikannya saat dump -7% = data tercemar regime
    # rugi, kesimpulan gate baru tak valid). K148 mencatat tiap kandidat BUY
    # yang lolos gate token-level tapi di-blok market-dump ke
    # logs/regime_shadow_mkt_blocked.jsonl utk pengukuran FORWARD
    # (counterfactual "seandainya lolos"). Nol efek ke keputusan.
    # Rollback: shadow_mkt_blocked_enabled=False + restart.
    shadow_mkt_blocked_enabled: bool = True
    # --- [K151 07/11] MKT/CDIST rows + snapshot buy/sell DexScreener (log-only) ---
    # Ekstensi pola K149: row market-blocked & cdist-blocked kini fetch txns DS
    # INLINE (bs_m5/m15/h1 + liq) supaya counterfactual kedua gate bisa
    # dibedakan buy-dominated vs sell-dominated. Reuse fetcher K140, pacing
    # >=3s per modul, fail-open. NOL efek keputusan.
    # Rollback masing-masing: flag=False (1 flag; row tetap ditulis tanpa bs).
    shadow_mkt_bs_enabled: bool = True
    # --- [K154 07/11] FALLBACK GECKOTERMINAL utk snapshot shadow (log-only) ---
    # DS bolong (429/down) pada sweep K140 = snapshot entry hilang permanen
    # (dedupe tanpa retry). Bila True: DS gagal → sweep fallback GT
    # (pacing >=10s, chain robinhood/4663). NOL efek keputusan.
    # Rollback: shadow_gt_fallback_enabled=False + restart (1 flag).
    shadow_gt_fallback_enabled: bool = True
    # --- [K155 07/11] VOL-RATIO USD buy/sell via GT /trades (opsi A: sweep saja) ---
    # DS tak punya split buy/sell USD — kasus VOLT: tx-count 250:26 (buy-dominated)
    # tapi USD $8K:$10K (sell-dominated) = distribusi whale tak terbaca.
    # Bila True: sweep K140 fetch GT /trades (2 call: pools→trades, gap 12s)
    # → vr_usd_/vbuy_/vsell_ m5/m15/h1 + gt_trades_n + vr_gt_ok di row.
    # Log-only, fail-open. NOL efek keputusan.
    # Rollback: shadow_volratio_gt_enabled=False + restart (1 flag).
    shadow_volratio_gt_enabled: bool = True
    # --- [K185b 16/11] GT FLOW CACHE utk ind-exit row (log-only, NOL gate) ---
    # DS tak punya m15 → FF1/FF3 (flip netbuy→net-sell, tweet @magersih) pakai
    # vr_usd_* dari cache gt_flow_cache.jsonl (producer tools/gt_flow_recent.py
    # via cron; NOL call GT di engine). Fail-open: cache kosong/basi → kolom None.
    # Rollback: shadow_gt_flow_enabled=False + restart (1 flag).
    shadow_gt_flow_enabled: bool = True
    # --- [K147 06/11] SHADOW FLOOR-ALT (log-only, NOL gate) ---
    # Hipotesis operator: floor mcap 500k terlalu kasar; patokan yang benar =
    # liquidity. Setup alt: mcap>=100k & liq>=50k (+vr-gate & fomo tetap jalan).
    # Historis pra-floor (liq aproksimasi K33-terbalik): mc 100-500k & liq>=50k
    # +vr+fomo PF 1,59 +$2.449; semua mc<500k & liq>=50k PF 1,90 +$6.489 —
    # TAPI floor mensensor band ini sejak 25/10 (0 trade) → OOS tak bisa
    # dibuktikan dari data riil. K147 mencatat kandidat yang K122 blokir tapi
    # lolos setup alt + lacak harga 48j (verdict WIN/DEAD/FLAT ala radar).
    # Log-only ke logs/regime_shadow_floor_alt.jsonl. Rollback: False + restart.
    shadow_floor_alt_enabled: bool = True

    # --- [K172-regime 12/11] SHADOW-DOWNTREND: skor downtrend 0-3 per token ---
    # Struktur(3 close turun) + retrace>=30% + demand mati(holders turun & vol
    # tak expanding). LOG-ONLY ke logs/regime_shadow_downtrend.jsonl — nol gate.
    # Hipotesis: skor>=2 saat entry berkorelasi outcome buruk → calon filter
    # entry, promosi WAJIB n>=30 + OOS split-waktu (aturan fleet).
    # Rollback: shadow_downtrend_enabled=False + restart (1 flag).
    shadow_downtrend_enabled: bool = True

    # [K158c 10/11] SHADOW DUP — bayangan kandidat BUY yang kontraknya klon/
    # kembar symbol dari token lain (state hidup + created lebih awal / liq>=5x).
    # Latar: census klon 10/11 — 16% state dup, 35% blok BVR dr grup dup, kasus
    # ANTHROPIG (klon liq $571 pump +506% membuat vonis blocked palsu).
    # LOG-ONLY nol gate. Rollback: shadow_dup_enabled=False + restart (1 flag).
    shadow_dup_enabled: bool = True
    # --- [K145 04/11] SHADOW CDIST-BLOCKED lane C (log-only, NOL gate) ---
    # Gate distribusi C (bab 13 Type-2, lh>=2 latch) = penghambat terbesar lane
    # C (Sep 97%, Okt 99%, Nov 100% kandidat diblok). Counterfactual historis
    # mustahil (0/105 token terblok masih punya kline/state — survivorship).
    # Catat tiap kandidat C yang di-blok ke logs/regime_shadow_cdist_blocked.jsonl
    # utk pengukuran forward & vonis threshold lh (OOS split-waktu, n>=20).
    # Nol efek ke keputusan. Rollback: shadow_cdist_blocked_enabled=False.
    shadow_cdist_blocked_enabled: bool = True
    shadow_cdist_bs_enabled: bool = True  # [K151 07/11] bs-snapshot dgn pacing 3s
    # [K132 04/11] SHADOW ladder lower-high lane B (log-only, nol gate) ---
    # Vonis kandidat G2 dari replay OOS 04/11: buang -$193 tapi 2/3 satu token
    # (VOLT) & STONK -$562 lolos → TIDAK dipasang; diukur forward dulu.
    # Saat BUY B: catat ratio entry vs high-14d ke logs/regime_b_ladder_shadow.jsonl.
    b_ladder_shadow_enabled: bool = True
    b_ladder_ratio_thr: float = 0.92
    # --- [K167 11/11] SHADOW MICRO-TP (log-only, NOL gate) ---
    # Latar (studi jurnal 30h): 246/427 trade (58%) sempat MFE>=+2% lalu close
    # NEGATIF; exit dominan jalur bar 4h (median -11%) — momen kecil hilang.
    # Instrumen: di jalur live K85 (~90s), saat live_px menyentuh
    # entry_px*(1+threshold) → tulis 1 baris ke logs/regime_shadow_microtp.jsonl
    # (+ baris "close" pasangan saat SELL). Dataset forward utk A/B
    # counterfactual ladder micro-TP (jual sebagian kecil lot di +2%) dgn
    # disiplin n>=30 per lane. NOL efek keputusan.
    # Rollback: shadow_microtp_enabled=False + restart (1 flag).
    shadow_microtp_enabled: bool = True
    shadow_microtp_threshold_pct: float = 2.0
    # --- [K169/K170 11/11] SHADOW EXIT OVERLAY lane D (log-only, NOL gate) ---
    # Latar (jurnal 30h lane D, n=53 SELL): TRAIL n=44 med -2,3% (med MFE 8,8%)
    # — trail 10% ikut turun dari peak rendah; lahir-merah (MFE<2%) n=16 med
    # -10,7% (sum -171pp). DESAIN: NOMFE live K134 sudah exit bars>=2 & MFE<10%
    # di harga pasar → overlay ini COUNTERFACTUAL: ukur fill hipotetis cap -5%
    # (K169 lahir-merah) & floor entry*0,97 utk posisi pernah hijau (K170
    # trail-floor) vs outcome exit nyata. Baris status per posisi + pasangan
    # close dgn outcome nyata → A/B counterfactual n>=30 sebelum dipasang.
    # Output: logs/regime_shadow_exit_overlay.jsonl. NOL efek keputusan.
    # Rollback: shadow_overlay_d_enabled=False + restart (1 flag).
    shadow_overlay_d_enabled: bool = True

    # --- [K204 30/11] SHADOW TP/SL HARD LANE C_POSTPUMP (log-only, NOL gate) ---
    # Keputusan counterfactual per tick (would-TP di entry*1.10 / would-SL di
    # entry*0.85) + pasangan close dgn outcome nyata → vonis n>=30.
    # Output: logs/regime_shadow_tpsl_c.jsonl. NOL efek keputusan.
    # Rollback: shadow_tpsl_c_enabled=False + restart (1 flag).
    shadow_tpsl_c_enabled: bool = True

    # --- [K175 15/11] SHADOW GMGN-BLOCKED (log-only, NOL gate) ---
    # Audit filter ChatGPT 15/11: gate K84 (honeypot/rug/top10>60%/bundler>30%/
    # sell_tax>10%) = satu-satunya gate besar TANPA lane shadow counterfactual
    # (semua gate lain punya: BVR K144, CDIST K145, MKT K148, FLOOR-ALT K147,
    # DUP K158c) — padahal memblok 144 entry di log live. Ambang alternatif
    # ChatGPT (top10<=25%, deployer<=3%) tak bisa divonis historis (survivorship,
    # kasus K144) → catat tiap kandidat BUY terblok K84 + snapshot DS + field
    # security yang sejak K84 tak pernah dipakai (wash_trading, rat_trader_rate,
    # smart_degen_count, renowned_count) ke logs/regime_shadow_gmgn_blocked.jsonl.
    # Vonis threshold di alat laporan setelah n>=30 + OOS split-waktu.
    # NOL efek ke keputusan. Rollback: shadow_gmgn_blocked_enabled=False + restart
    # (1 flag; bs-snapshot terpisah: shadow_gmgn_bs_enabled=False).
    shadow_gmgn_blocked_enabled: bool = True
    shadow_gmgn_bs_enabled: bool = True  # [K151 pola] bs-snapshot dgn pacing 3s
