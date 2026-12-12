# K202 EVAL — Gate Dump Global ON vs OFF (vonis 12/12/2026)

**Eksperimen:** `market_dump_gate_enabled=False` sejak K202 28/11 (rencana 3-7 hari,
nyata 14 hari). Gate asli: BUY diblok saat mcap global 24h < -3% (K11(ii)).

## Metode (counterfactual exit-engine, bukan naive-horizon)
- Event dump diambil dari shadow bcflip `mcap_24h_pct < -3` (log-only tetap jalan).
- BUY journal pasca-28/11 yang masuk window dump (proxy ±10..60 menit) dinilai
  pakai realized PnL SELL pasangannya masing-masing (exit engine nyata).

## Hasil RH-4663 (gate off 28/11 → 12/12)
- Dump events: 9 (29/11 -5,55%; 02-04/12 -3,82%). BUY kena window: 12-15 tergantung lebar proxy.
- Realized kandidat keblok: **+$9 s/d +$22** (WR 21-27%) di semua lebar window.
- Net gate ON = -(realized keblok) ≈ **-$9 s/d -$22** → gate ON justru sedikit merugikan.
- Bahan: entry C mikro saat dip ringan tetap profit-tipis; tanpa satu pun kejadian
  dump dalam (the dump gate tidak pernah diuji di crash beneran).

## Hasil SOL (bot hidup 28/11)
- Dump events: 75, SEMUA terkonsentrasi 28/11-30/11 (3 hari pertama bot).
- BUY kena window: 86/229 (75 C_POSTPUMP + 11 B_MOMENTUM).
- Realized keblok: **Σ -$5,21 ≈ netral** (selamatkan $418 vs bunuh $413).
- Komposisi: 4 winner B = mayor RAY/JTO/Bonk (+$196) — kelompok yang kini SUDAH
  diblok K239 (B mayor ≥$50M); 2 loss B (PYTH/WIF -$104); bulk C mikro net negatif tipis.
- mcap kandidat keblok: p25 $41k / p50 $148k — mayoritas mikro.

## VONIS
1. **Gate dump tetap OFF (status quo, default False)** — counterfactual 14 hari
   menunjukkan nilai ≈ 0 (RH -$9..-22, SOL ±0). Ambang -3% terlalu sering nyala
   saat dip ringan dan memblok entry yang hasilnya bukan bencana.
2. Eksperimen K202 **ditutup**, tidak di-extend tanpa alasan baru.
3. Nilai "asuransi crash" gate ini TIDAK TERUJI — window observasi cuma punya
   dip -3,8..-5,6%, tidak ada crash beneran. Kalau mau diuji ulang, arm ketat
   `< -5%` + log-only shadow, bukan balik ke -3%.
4. Shadow mkt_blocked & bcflip biarkan jalan (log-only) — bahan evaluasi berikutnya.

*Bukti: journal RH/SOL + shadow bcflip (snapshot 12/12 14:55). Skrip analisis
ad-hoc (execute_code), angka mentah di percakapan 12/12.*
