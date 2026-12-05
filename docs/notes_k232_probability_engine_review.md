# CATATAN K232 — Review share "Combined Probability Engine" (04/12/2026)

Sumber: share GPT 14 seksi (Direction/Target/Dump model, fusion Bayesian+
XGBoost+Monte Carlo+Markov, isotonic calibration, 5 horizon 15m-12h, gate
entry bertingkat 55/60/70/80, dump>35% reject, NO_TRADE saat data stale).

## PETA vs SISTEM KITA

| Konsep share | Status di sistem kita |
|---|---|
| 8 kelompok fitur (price/vol/orderflow/liq/whale/exhaustion/holder/regime) | Semua sudah ada (lane K208/K217/K227/K28, regime engine) |
| Target model: P(TP sebelum SL) first-passage | **K231 barrier shadow** — versi paling jujur: 1 pasangan barrier, ambigu=kalah |
| Dua target terpisah (+12/+20, jangan dijumlah) | K231 sudah: barrier utama +30/−15 (B live) + sekunder +40/−20 (D live, report-only) |
| Calibration sebelum dipakai (Brier/reliability, "80% harus beneran 80/100") | K231 Q1: Brier + reliability per kuintil skor, split waktu |
| NO_TRADE saat data stale | Sudah jalan (market-state gating, pelajaran detector stale) |
| Optimasi bukan win-rate saja → calibrated P × expectancy × downside | Vonis lane kita memang Σpnl/expectancy; tabel K231 menambah dimensi P |

## YANG DITOLAK (dengan alasan eksplisit)

* Fusion meta-classifier + XGBoost + Monte Carlo + Markov + 5 horizon:
  butuh n ribuan path terkalibrasi; kita punya ratusan. Pada n kecil ini
  mesin overfit — persis pola "kompleksitas kalah OOS" (bekuan K218/K230).
* Gate entry bertingkat 55/60/70/80: TIDAK boleh dipasang sebelum tabel
  kalibrasi K231 terpublikasi. Prereg K231 sudah melarang tabel dikonsumsi
  gate live; kalau mau, = prereg baru dgn angka beku dari tabel terpublikasi.
* Target +12/+20 dari chat: angka barrier HARUS dari config live (prereg
  K231 mengambil +30/−15 dan +40/−20 dari mom_/d_tp_pct+sl_pct) — bukan
  angka baru dari bacaan.

## CATATAN MATEMATIS (dari share, layak diingat saat vonis K231)

* Klaim share "P(+20%) tidak boleh > P(+12%) utk path & SL sama": benar
  sebagai intuisi first-passage TAPI TIDAK dijamin matematis utk proses
  arbitrer (utk driftless Brownian, P(hit a sebelum −b)=b/(a+b) — pasangan
  30/15 dan 40/20 berbanding sama → P-nya SETARA, bukan monotonic).
  Konsekuensi: saat vonis K231, bandingkan tabel dua barrier sebagai
  konsistensi eyeball, BUKAN sebagai asersi monotonic keras.
* Target & dump = first-passage saling eksklusif → jangan dijumlah.
  K231 sudah: outcome satu-hot (win/loss/ambig), ambigu=kalah.

## KEPUTUSAN

Tidak ada build baru dari share ini. K231 + K230 + K227 sudah mencakup
inti matematisnya dgn cara yang selaras doktrin. Share disimpan sebagai
referensi pipeline "kalibrasi → tabel terpublikasi → baru gate (prereg baru)".
