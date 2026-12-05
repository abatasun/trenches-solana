"""K128 (01/11): entry A_EARLY dimatikan via cfg.a_early_entry_disabled.

Menguji _make_strategy murni (tanpa jaringan/state):
- flag True  → None (entry lane mati)
- flag False → EarlyStrategy (rollback OK)
Posisi lama exit-only: _make_strategy hanya dipanggil utk strategy BARU; posisi
yang sudah open tidak lewat jalur ini (di-restore dari state).
"""
import dataclasses
import importlib.util
import sys
from pathlib import Path

ROOT = Path(r"D:/bots/trenches-playbook-bot")
sys.path.insert(0, str(ROOT / "src"))

from regime.config import RegimeConfig  # noqa: E402
from regime import engine as eng  # noqa: E402


class _ST:
    token = "0x" + "a" * 40
    symbol = "T"
    mcap_usd = 600_000.0


def _cfg(flag: bool) -> RegimeConfig:
    c = RegimeConfig()
    c = dataclasses.replace(
        c,
        sizing_tier_enabled=False,
        a_early_entry_disabled=flag,
    )
    return c


def test_k128_flag_on_disables_entry():
    s = eng._make_strategy("A_EARLY", _cfg(True), _ST(), 1000.0)
    assert s is None, "flag ON harus return None (entry mati)"


def test_k128_flag_off_keeps_entry():
    s = eng._make_strategy("A_EARLY", _cfg(False), _ST(), 1000.0)
    assert s is not None, "flag OFF harus tetap buat EarlyStrategy (rollback)"
    assert type(s).__name__ == "EarlyStrategy"


def test_k128_other_regimes_unaffected():
    # [K129 01/11] lane D kini diatur flag d_entry_disabled (default True) —
    # asumsi lama "D tetap entry" diganti keputusan K129; untouched-lane test
    # pindah ke C_POSTPUMP (mesin utama) agar intent tetap teruji.
    s = eng._make_strategy("C_POSTPUMP", _cfg(True), _ST(), 1000.0)
    assert s is not None and type(s).__name__ == "PostPumpStrategy"


def test_k128_config_flag_default_true():
    c = RegimeConfig()
    assert getattr(c, "a_early_entry_disabled", False) is True


def test_k128_anti_clobber_k105_flags():
    cfg_txt = (ROOT / "src/regime/config.py").read_text(encoding="utf-8", errors="ignore")
    assert "b_mom_entry_disabled: bool = False" in cfg_txt
    assert "c_entry_disabled: bool = False" in cfg_txt


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"{len(fns)}/{len(fns)} PASS")
