# KASUS STUDI K209 — Ht6NzHQ2 ("Fortnite2", Solana) 30/11

Token: `Ht6NzHQ2fhsbV8DFBEGuQcWRoTroNcuLrhY8JdNU4wvw`
Pool: `14DejFkUPjarfbKZvj6KJzpSLH2xxir8kyg6g2zn59R9` · Discovery K28 SM 29/11 13:29 WIB
Status: **KASUS PERTAMA post-mortem K209** — bukti kontempolan gate fomo-stale,
sekaligus sampel tunggal (n=1) utk kajian gate distribusi lower-highs (BUKAN dasar ubah gate).

## Timeline (journal + state + GeckoTerminal 30/11 05:5x WIB)

| Waktu (WIB) | Kejadian | Px bot lihat |
|---|---|---|
| 29/11 13:29 | K28 discovery smart-money → masuk universe | — |
| 15:33 | BUY #1 $50 (C_POSTPUMP, absorb 3 bar) | 0.0002597 |
| 15:50 | SELL K85 trailing −7,1% (−$3,53) | — |
| 18:12 | BUY #2 $50 (retrace dalam) | 0.0002203 |
| 19:40 | SELL **TP +20% (+$10,00)** | — |
| 19:54 | BUY #3 $50 | 0.0002809 |
| 20:13 | SELL K85 trailing −7,0% (−$3,49) | — |
| 20:15 | SKIP: **fomo Δ+161** (K37/K44) | 0.0002692 |
| 22:06 | NOTE flip regime C→A_EARLY (tanpa BUY) | 0.0003743 |
| 23:19 | SKIP: **fomo Δ+161** (angka SAMA persis) | 0.0003280 |
| 00:49 | SKIP: distribusi (2 lower-highs, bab 13 Type-2) | 0.0002616 |
| 02:27 | SKIP: **fomo Δ+161** (lagi, sama persis) | 0.0002208 |
| 03:25 | SKIP: distribusi (2 lower-highs) | 0.0002089 |
| 30/11 05:55 | (di luar bot) | **0.0004133** |

Hasil 3 trade bot: net **+$2,98** ($50/posisi; −3,53 +10,00 −3,49).
Harga per 30/11 05:55: $0.0004133 — **+98% dari bar terakhir yang bot lihat
(0.000209)**, 1h +19%, 6h +44%, 24h +1.182%, vol 24h $3,14M, FDV $407k, liq $52k.

## Anatomi kegagalan (4 lapisan, per lapisan)

1. **Fomo gate K37/K44 + Δ STALE — pelaku utama, SUDAH DIPERBAIKI K209.**
   Δ+161 identik persis di 20:15, 23:19, 02:27 (span 6j, nol perubahan) =
   cache holders beku. Gate makan angka mati; entri di retrace −41% dari puncak
   lokal (momen entry C ideal) diblok 3x berturut. Leg +98% lewat.
   → K209 (master switch fomo_band_enabled=False) live 30/11 02:40; SKIP fomo
   terakhir di token ini 02:27, setelah itu nol. Fix tanpa kerja tambahan.

2. **Gate distribusi lower-highs (bab 13 Type-2) — pemblokir aktif pasca-K209.**
   Di 00:49 & 03:25 (retrace 75%+, zona entry terbaik menurut kajian micro-entry
   55–85%) gate membaca 2 lower-highs = distribusi. Untuk token ini keliru —
   struktur sebenarnya consolidation/bull-flag yang break. **TAPI n=1, bukan dasar
   ubah gate** — gate yang sama menahan loss di kasus lain. Direvonis lewat kajian
   micro-entry SOL (prereg: n≥60 + ≥7 hari, split TRAIN/OOS), bukan lewat kasus
   tunggal (anti p-hacking, disiplin sama dgn prereg K208).

3. **Celah antar-siklus — struktural, BY DESIGN.** Bar 4h terakhir di state =
   close 0.000209 (bar 03:00 masih berjalan); cycle berikutnya stagger K189 ke
   ±06:20. Kenaikan +19%/1h terjadi di window antara fetch. Bot memang tidak
   melihat antara cycle; dan K9b (live-dev gate) sengaja MENOLAK entry saat harga
   live menyimpang jauh dari bar = proteksi phantom fill. Trade-off sadar:
   kebal harga bohong, buta vertical move. Tidak ada fix yang tidak
   menambah risiko lain (scan lebih cepat = kuota GMGN/Gecko; percaya live px
   tanpa bar = buka phantom K92b).

4. **Flip regime C→A→C (22:06)** — saat puncak 0.000374 regime sempat A_EARLY
   tanpa BUY (kondisi entry A tidak terpenuhi), lalu balik C. Catatan saja.

## Pelajaran tercatat

- K209 terbukti berharga dalam <24 jam: kasus nyata pertama yang terdokumentasi
  lengkap (journal + state + harga luar), bukan retrospeksi samar.
- Anti-teaching-moment: kegagalan #2 dan #3 TIDAK dijadikan alasan ubah gate
  malam ini. Satu kasus = hipotesis; vonis tetap butuh cohort prereg.
- Untuk kajian micro-entry SOL: tambahkan field `fomo_skip_streak` (berapakali
  berturut token di-SKIP fomo sebelum move) sebagai fitur kandidat — kasus ini
  streak-nya 3.

## Reproduksi

```
grep "Ht6NzHQ2" D:/bots/trenches-solana/logs/regime_journal.csv
curl "https://api.geckoterminal.com/api/v2/networks/solana/pools/14DejFkUPjarfbKZvj6KJzpSLH2xxir8kyg6g2zn59R9"
```
