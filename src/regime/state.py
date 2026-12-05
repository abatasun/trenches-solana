"""Regime v2 — TokenState (data faktual per token) + persistence.

TokenState = FAKTA (bars, umur, mcap, liq, migrated, vol/liq trend).
TIDAK berisi logika strategy. Classifier & strategies membacanya.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field, asdict, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
STATE_DIR = ROOT / "logs" / "regime_state"


@dataclass
class Bar4H:
    ts: float
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class TokenState:
    """Data faktual satu token (dari Gecko/dexscreener). Diperbarui tiap cycle."""
    token: str
    symbol: str
    pool_address: str
    now_ts: float = field(default_factory=time.time)
    pool_created_ts: float | None = None
    mcap_usd: float = 0.0
    liquidity_usd: float = 0.0
    migrated: bool = False
    bars_4h: list = field(default_factory=list)   # list[list[ts,o,h,l,c,v]] ascending
    holders: int | None = None
    top10: float | None = None
    liq_history: list = field(default_factory=list)  # snapshot liq per cycle
    holders_history: list = field(default_factory=list)  # snapshot holders per cycle
    strategy_pos: dict | None = None    # posisi terbuka (persist antar restart)
    strategy_regime: str | None = None  # regime saat posisi dibuka
    launchpad: str | None = None        # GMGN launchpad (persist — sekali deteksi)

    # [B 07/10] sumber bar terakhir: gecko (per-pool) | gmgn (per-token) | prev (basi).
    # Verifikator butuh ini — basis dari GMGN tak terikat pool (kelas MARIO/FAMI).
    bar_src: str = ""

    # [A 07/10] LANE SHADOW C — posisi C yang TIDAK dieksekusi tapi tetap dilacak.
    # Field TERPISAH dari strategy_pos supaya tool/verifier/health lama tak melihatnya
    # sebagai posisi nyata (tak memakan slot K82, tak masuk ledger utama).
    shadow_pos: dict | None = None

    # [a 07/10] bar terakhir yg sudah dihitung gate ENTRY (per key: demand_d/absorb_early/…).
    # Dipersist supaya "n bar" tidak reset ke 0 tiap restart engine (WARN PERSIST hilang).
    gate_ts: dict = field(default_factory=dict)

    # [DIAG 07/10] jejak posisi terakhir yang ditutup (post-mortem basis tp/price).
    # Wajib jadi field dataclass: from_dict() memfilter key tak dikenal.
    last_closed_pos: dict | None = None
    last_closed_ts: float | None = None

    # --- derived helpers (pure) ---
    def age_s(self) -> float | None:
        if self.pool_created_ts is None:
            return None
        return self.now_ts - self.pool_created_ts

    def peak_48h(self) -> float | None:
        if not self.bars_4h:
            return None
        return max(b[2] for b in self.bars_4h[-12:])  # 12 bar 4h = 48 jam

    def retrace_from_peak_pct(self) -> float | None:
        peak = self.peak_48h()
        if not peak or peak <= 0:
            return None
        return (self.bars_4h[-1][4] / peak - 1) * 100

    def vol_expanding(self, thresh: float = 1.2) -> bool:
        if len(self.bars_4h) < 6:
            return False
        recent = [b[5] for b in self.bars_4h[-3:]]
        prior = [b[5] for b in self.bars_4h[-9:-3]]
        if not prior or not recent:
            return False
        return sum(recent) / len(recent) > sum(prior) / len(prior) * thresh

    def liq_rising(self, bars: int = 2) -> bool:
        liqs = [x for x in (self.liq_history or []) if x and x > 0]
        if len(liqs) < bars + 1:
            return False
        return all(liqs[i + 1] >= liqs[i] for i in range(len(liqs) - bars - 1, len(liqs) - 1))

    def close_near_peak(self, pct: float = 0.90) -> bool:
        peak = self.peak_48h()
        if not peak or peak <= 0:
            return False
        return self.bars_4h[-1][4] >= peak * pct

    def holders_rising(self, bars: int = 2) -> bool:
        """PDF bab 24 #2 / bab 3-B: holders ↑ sebagai syarat momentum.
        NAIK (bukan flat): titik terakhir > titik bars lalu."""
        hs = [x for x in (self.holders_history or []) if x and x > 0]
        if len(hs) < bars + 1:
            return False  # belum cukup data → False (belum terbukti, bukan terbukti)
        return hs[-1] > hs[-1 - bars]

    def vol_collapsed(self, frac: float = 0.2) -> bool:
        if len(self.bars_4h) < 9:
            return False
        recent = sum(b[5] for b in self.bars_4h[-3:]) / 3
        prior = sum(b[5] for b in self.bars_4h[-9:-3]) / 6
        return prior > 0 and recent < prior * frac

    # --- persistence ---
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "TokenState":
        # K48a-audit fix: buang key tak dikenal (underscore attr runtime era lama
        # seperti _unit_mismatch/_live_px yang pernah ter-tulis ke file) — dulu
        # TypeError → load_token_state swallow → return None → posisi strategy_pos
        # ikut hilang dari restore (kasus RKST 0x8d1612b4, file masih berisi
        # "_unit_mismatch": true dari 06/09).
        valid = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in valid})


def load_token_state(token: str) -> TokenState | None:
    p = STATE_DIR / f"{token}.json"
    if not p.exists():
        return None
    try:
        return TokenState.from_dict(json.loads(p.read_text(encoding="utf-8")))
    except Exception:
        return None


def save_token_state(st: TokenState) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    p = STATE_DIR / f"{st.token}.json"
    try:
        # fix 04/10: tulis ATOMIK (tmp + os.replace). Sejak K85 watch loop juga
        # menulis state (exit intra-bar), dua thread bisa menyentuh file yang sama;
        # torn write → json.loads gagal → load_token_state balik None → strategy_pos
        # hilang (pola FAMI 03/09). os.replace atomik di Windows.
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(st.to_dict(), indent=1), encoding="utf-8")
        os.replace(tmp, p)
    except Exception as e:
        print(f"[state] gagal save {st.token[:10]}: {str(e)[:60]}")


def trim_bars(bars: list, keep: int = 240) -> list:
    """Simpan maksimal keep bar (240 bar 4h = 40 hari)."""
    if len(bars) <= keep:
        return bars
    return bars[-keep:]
