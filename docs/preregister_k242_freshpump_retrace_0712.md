# PREREG K242 — Fresh-Pump Retrace Catcher (SOL instance, SHADOW dulu)

Tanggal: 07/12/2026 · Status: DITULIS SEBELUM implementasi shadow · Jenis: riset profil entry baru, LOG-ONLY
Latar: pertanyaan operator "kenapa SATINU-like jarang kena" → bedah 139 token radar
Discovery SOL (07/12): 47% flat, 38% mati, 3% pump vertikal (no entry), **1% pump≥300%+retrace**.
Lane A mati sejak K128 (PF 0,03). Prereg ini MENCIPTAKAN pengukuran untuk profil yang berbeda:
bukan "token muda apa pun" (A), tapi **pump segar yang sudah mulai memberi retrace**.

## Hipotesis (dikunci sekarang)
Token pump.fun SOL yang memenuhi SEMUA syarat berikut saat terdeteksi cycle:
1. Umur pool ≥ 6j (hindari fase snipe/dump menit awal) dan < 72j
2. Pump ≥ +300% dalam 24j (DexScreener priceChange.h24)
3. **Retrace aktif**: priceChange.h6 < 0 (6 jam terakhir merah) — fase vertikal selesai
4. Likuiditas ≥ $50k (mampu menampung sizing $100-500 tanpa impact >0,6%)
5. Bukan native/mayor (bukan so1111/WBTC/SOL dkk — simbol [SM])

…cenderung membentuk setup absorb→reclaim ala lane C dan hasilnya (forward,
join ke jurnal BUY/SELL bila suatu saat entry mekanisme mana pun menyentuhnya,
atau diukur murni dari harga: Δ dari ts-kandidat ke SELL-barketentukan oleh
kriteria di bawah) lebih baik daripada base rate radar (85% noise).

## Desain pengukuran (SHADOW — nol trading)
- Shadow menulis 1 baris per (token, kandidat-terpenuhi, jam) ke
  `logs/regime_shadow_freshpump.jsonl`:
  `ts, iso, token16, symbol, age_h, pump24h_pct, retrace6h_pct, liq_usd, mcap_usd, px`
- Sumber data: DexScreener token endpoint (cache 10 mnt, fail-open — gagal = skip,
  tidak pernah mengganggu loop trading).
- Trigger pengecekan: di blok DISCOVERY (sudah 1 call/cycle) + saat token masuk
  scan fast-lane. TIDAK menambah regime, TIDAK menambah BUY path.
- Kriteria dedupe: 1 baris per token per jam maksimal.

## Kriteria vonis (TERKUNCI SEKARANG — tidak boleh diubah setelah data masuk)
- **Evaluasi pertama** setelah n_kandidat_unik ≥ 30 ATAU usia shadow ≥ 21 hari
  (mana yang lebih dulu).
- Outcome per kandidat = harga max(+30d, sampai-evaluasi) vs harga-saat-kandidat:
  - **LAYAK LANJUT** (buat prereg gate entry sungguhan): median MFE ≥ +40% DAN
    ≥ 30% kandidat pernah menyentuh retrace ≥ 20% dari puncak-30d (entry-able
    kedua), DAN ≤ 25% kandidat mati total (liq <$5k) dalam 7 hari.
- **TOLAK** (profil diarsip, lane A tetap mati): median MFE < +25% ATAU
    > 40% kandidat mati dalam 7 hari.
- Di antara kedua zona = PERPANJANG pengamatan 14 hari sekali saja, lalu vonis
  dengan kriteria yang sama pada n yang lebih besar.
- Baseline pembanding (dari bedah 07/12): base rate radar = 1% entry-able,
  85% noise. Shadow ini mengukur apakah filter 5 syarat menaikkan rasio itu
  secara bermakna.

## Batas & kejujuran metode
- Pengukuran harga via DexScreener = bidang publik; MFE dari harga max harian
  bisa overstate (wick tak tercapai) → kriteria sengaja longgar (+40% median).
- n target ≥ 30: bila radar hanya memunculkan ~1-3 kandidat/hari, evaluasi
  pertama realistis ±2-3 minggu.
- NOL perubahan ke gate/regime/sizing. Rollback: `shadow_freshpump_enabled=False`
  + restart (1 flag).
