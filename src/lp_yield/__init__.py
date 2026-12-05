"""LP Yield Bot — paper trading CLMM LP di Robinhood Chain.

Strategi: provide liquidity ke pool CLMM major-pair (NET/USDG 1.5%) dgn range
aktif yang di-rebalance tiap cycle bila harga keluar range. Ukur:
  - fee accrual (share x pool volume x fee tier x capture rate)
  - IL mark-to-market (nilai posisi LP vs HODL aset awal)
  - PnL bersih = fee + farm reward − IL − gas/slippage

DESAIN JUJUR (paper):
- Komposisi posisi disimulasikan dari rasio reserve pool on-chain (Gecko).
- Fee capture rate KONSERVATIF 30% (asumsi range aktif CLMM di pool dgn LP
  profesional lain). Bukan angka profit — adalah asumsi yang harus divalidasi
  dgn mark-to-market IL.
- Criteria kill: PnL bersih < HODL equivalent setelah 30 hari, atau MDD > 20%.
- PAPER ONLY. Tidak ada transaksi nyata, tidak ada kredensial.

Modul:
  config.py      — LPConfig (dataclass, FROZEN pattern sama dgn trenches)
  state.py       — LPState + journal CSV
  executor.py    — simulasi deposit/rebalance/withdraw + fee/IL math
  runner.py      — poll 6h: fetch pool snapshot, update posisi, journal
  cli.py         — entry point: run / status
"""
