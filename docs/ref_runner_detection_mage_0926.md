# Referensi: Runner Detection — Mage (@magersih), Sept 2026

> Sumber: Google Drive "Runner Detection: Absorption, Market Memory, dan State Machine"
> (file id `1a_4Nafx2DLS_qwcVj3hjsW45WEZz71Dg`, diarsipkan 17/12/2026).
> Status: **essay konseptual, bukan backtest** — semua threshold miliknya = starting point,
> nol bukti kuantitatif. Rating bintang = opini penulis.

## 1. Klaim inti
Edge = deteksi *absorption* (downside diserap, upside belum repriced), bukan prediksi kenaikan.
Pertanyaan benar: siapa menyerap saat seller datang, berapa price impact-nya, siapa
menggantikan whale lama, apakah setelah TP demand mati atau reaccumulate.

## 2. Sinyal ⭐5 penulis → status di stack kita
| Sinyal dokumen | Status di trenches-solana |
|---|---|
| Absorption / LADS | **Sudah**: K208 seller-exhaustion absorption proxy (sell besar + harga diam); LADS observasional di `live_paper.py` |
| Volume leading / price lagging (entry flow) | **Sudah**: K185 `ind_entry_oos.py` gate entry flow ala @magersih (16/11) |
| Exit pakai volume/flow | **Sudah**: K185 `ind_exit_oos.py` |
| Ugly reaccumulation | **Sudah** (log-only): `shadow_ind_entry.py` |
| Downside efficiency (Δprice/net sell) | Belum persis; ~80% tumpang tindih dgn proxy K208 — nilai tambah marjinal |
| Wallet behavioral memory | Belum; butuh infra data besar — backlog |
| Wallet rotation > wallet count | Belum; backlog |
| Liquidity migration (trend+concentration, bukan TVL statis) | Belum; backlog |
| Structural TSL (stop di bawah HL) | **Ide serupa SUDAH DITOLAK** di data kita: K214 adaptive-SL (vonis 10/12) |
| Post-TP reaccumulation (TP = state transition) | Tidak cocok dgn desain Unicrit TP +10% auto-close; lane SOL freeze K249b |
| Chain-regime weight (SOL=velocity, BSC=depth, RH=flow-sensitivity) | Lensa RH relevan HANYA jika paper LP 4663 LULUS vonis n≥30 |

## 3. Penilaian
- LAYAK disimpan sebagai checklist fitur kandidat; BUKAN blueprint kerja.
- Bagian paling benar: caveat backtest — profit memecoin terkonsentrasi di sedikit
  extreme winners (hapus 3 top trade bisa balik negatif); wajib cek max DD,
  profit concentration, FP rate, precision/recall, walk-forward. = praktik OOS kita.
- Jangan tambah gate baru ke lane beku (K249b FREEZE) hanya karena essay menilai ⭐5.
- Relevansi aktif tunda sampai: (a) vonis LP non-dust 4663 (cron 590dc44891f6),
  atau (b) lane SOL dibuka lagi.

## 4. Angka market di dokumen (snapshot Sept 2026, TANPA link — verifikasi sendiri jika dipakai)
SOL DEX vol ~$1.96B/24h; BSC ~$1.55-1.64B (~1.96M addr/24h);
RH Chain ~$1.37-1.61B dgn likuiditas DEX cuma ~$114M → high flow sensitivity;
RH: TVL ~$0.9B, stables ~$1B, bridged >$3B, Uniswap V3/V4 dominan.
