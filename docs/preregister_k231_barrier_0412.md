# PREREG K231 — Barrier Probability Shadow + Kalibrasi GT (04/12/2026)

Sumber: share GPT "Probability Prediction Engine" (04/12). Yang disedot HANYA
dua ide murah: (a) kalibrasi/Brier sinyal GT, (b) barrier "TP sebelum SL".
Skor berbobot 8-param + sigmoid DITOLAK — doktrin bekuan K218/K230: gate
2-param > skor berbobot, kompleksitas kalah OOS.

## PERTANYAAN

* Q1 (diagnostik): seberapa terkalibrasi sinyal GT sekarang — apakah
  has_signal=True benar-benar berarti ~X% dari kelompok itu fwd_ret NET > 0?
  Brier score + reliability per bucket skor, per split waktu.
* Q2 (barrier): dari kandidat GT, berapa P(menyentuh TP dulu sebelum SL)?
  Angka TP/SL DIBEKUKAN dari config live (bukan tuning):
  - barrier utama: +30% sebelum −15% (pasangan live B_MOMENTUM: mom_tp_pct/mom_sl_pct)
  - barrier sekunder (hanya laporan): +40% sebelum −20% (D: d_tp_pct/d_sl_pct)

## RUANG LINGKUP (dibekukan)

* Log-only shadow di seller_exhaustion_gt.py (pola K227/K230). NOL sentuhan
  engine.py — pair_gt sudah dipanggil engine tiap cycle per token dgn live px.
* NOL API baru, nol efek ke has_signal/executor/jurnal/sizing live.
* Output: logs/regime_barrier_gt.jsonl (event `barrier`).
* MFE/MAE = running max/min harga live vs cand_px, diupdate di pair_gt()
  untuk kandidat belum paired dlm window 20-72j ( hanya bila |Δ| ≥ 0,5pp
  utk batas tulis disk).

## SEMANTIK VONIS BARRIER (dibekukan — konservatif)

* Path lengkap = kandidat dgn MFE/MAE terfinalisasi (paired ATAU umur
  ≥ PAIR_MAX_AGE_S/expired).
* Keterbatasan sampling (jujur): MFE/MAE = ekstrem antar-cycle
  (~9-60 mnt), bukan tick-true. Dip/naik tipis di antara dua cycle bisa
  terlewat → hit_sl bisa under-count → P(menang) cenderung SEDIKIT
  OVERESTIMASI. Konsekuensi: tabel dibaca dgn diskon, bukan angka presisi.
* Menang = hit_tp (MFE ≥ +30%) DAN TIDAK hit_sl (MAE > −15%).
  KASUS AMBIGU (keduanya tersentuh, urutan tak diketahui karena kita hanya
  punya ekstrem, bukan urutan tick) dihitung KALAH — konservatif, anti
  inflasi probabilitas. Keterbatasan ini dicatat jujur, bukan disembunyikan.
* Kalibrasi Q1: Brier = mean((p̂ − y)²), y = fwd_ret_net > 0; bucket skor
  se_score kuintil; reliability = win-rate aktual per bucket.
* Vonis = TABEL probabilitas, BUKAN gate. Publikasi tabel saat n ≥ 50 path
  lengkap (blok ALL) — sebelum itu status "menunggu". Re-split TRAIN/OOS
  waktu blok utuh seperti K230.
* Tabel ini TIDAK PERNAH dikonsumsi gate live. Kalau suatu saat mau dipakai,
  = prereg BARU dgn freeze angka dari tabel terpublikasi.

## KESELAMATAN

* Fail-open, tak pernah raise. Rollback 1 flag: BARRIER_SHADOW=0 + restart.
* Tanpa posisi nyata, tanpa interaksi jurnal trade engine.
* Live pickup: ikut restart engine SOL berikutnya (elevated, butuh UAC — izin user).

## STATUS AWAL

* K230 (sizing conviction) live 04/12, vonis menunggu K227. K231 nomor bebas.
* pair_gt saat ini TIDAK merekam path (hanya fwd titik-ke-titik) — koleksi
  MFE/MAE mulai dari pickup K231; histori lama tak bisa dipakai utk barrier.
