# -*- coding: utf-8 -*-
"""K103: cross-rate utk quote 'other'.

Root cause (bukti probe 1-7):
- PEPTIDES quote = LLY (bukan ETH/WETH/USDG) → classify_quote='other'
  → _quote_factor None → px_usd=None → verdict FAIL 'harga kosong'.
- 193/688 event shadow 7d kena 'other' (28%) → kolom px_onchain kosong.
- Slot0 pool 'other' TERBACA (bukan revert); hanya konversi USD yang hilang.
- Solusi terbukti probe-7: px_usd = px_base_in_quote * (USDG per quote-token),
  cross-rate dari pool terbesar quote-token/USDG (baca block yang sama).
- BUKTI ANGKA: PEPTIDES = 0.00010931 vs DS 0.0001089 → dev 0,38% (di bawah
  ambang HARD 1%). LLY dec=6... BUKAN: USDG dec=6 (key raw price: dec0-dec1).

Desain K103 (shadow-only, nol gate, fail-open):
- Modul kecil `crossrate.py`: resolve quote 'other' → (quote_addr, pool, kind)
  dari DexScreener pair terbesar quote-token/USDG; baca slot0 pool itu saat
  flush (block pin yang SAMA), hitung USDG-per-quote, cache TTL 15 menit.
- reader (shadow_onchain): kalau classify_quote(quote)=='other' → pasang
  px_usd via crossrate; verdict kembali dihitung normal (HARD=USD-terms vs DS).
- Gagal apa pun → px_usd tetap None (FAIL seperti dulu). Nol efek ke gate.
"""
