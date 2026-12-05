"""K82 fix 09/10 — counter posisi open per-token + saklar RISK_MAX_OPEN.

Regresi: counter lama (net global ΣBUY-ΣSELL) UNDERCOUNT saat satu token
punya >1 posisi terbuka → gate max-open meleset.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from regime import engine as E  # noqa: E402

HDR = "ts,event_kind,token,symbol,usd\n"
# AAA: 3 BUY / 1 SELL -> net 2 (1 posisi open) ; BBB: tutup ; CCC: 1 open
BODY = (
    "1,BUY,0xAAA,AAA,0\n2,BUY,0xAAA,AAA,0\n3,BUY,0xAAA,AAA,0\n4,SELL,0xAAA,AAA,0\n"
    "5,BUY,0xBBB,BBB,0\n6,SELL,0xBBB,BBB,0\n"
    "7,BUY,0xCCC,CCC,0\n8,NOTE,0xCCC,CCC,0\n"
)


def _j(tmp_path):
    p = tmp_path / "j.csv"
    p.write_text(HDR + BODY, encoding="utf-8-sig")
    return p


def test_open_count_per_token_bukan_net_global(tmp_path):
    old = E.JOURNAL
    try:
        E.JOURNAL = _j(tmp_path)
        # net global lama = 5 BUY - 2 SELL = 3 (SALAH); per-token = 2 (AAA, CCC)
        assert E._open_positions_count() == 2
    finally:
        E.JOURNAL = old


def test_open_count_journal_hilang(tmp_path):
    old = E.JOURNAL
    try:
        E.JOURNAL = tmp_path / "tidak-ada.csv"
        assert E._open_positions_count() == 0
    finally:
        E.JOURNAL = old


def test_risk_max_open_default_dan_env(monkeypatch):
    monkeypatch.delenv("RISK_MAX_OPEN", raising=False)
    assert E._risk_max_open() == 30            # default = config = perilaku lama
    monkeypatch.setenv("RISK_MAX_OPEN", "12")
    assert E._risk_max_open() == 12
    monkeypatch.setenv("RISK_MAX_OPEN", "abc")
    assert E._risk_max_open() == 30            # nilai rusak -> default
    monkeypatch.setenv("RISK_MAX_OPEN", "0")
    assert E._risk_max_open() == 30            # 0 bukan cap valid
    monkeypatch.setenv("RISK_MAX_OPEN", "12.0")
    assert E._risk_max_open() == 12


def test_gate_max_open_menghormati_saklar(monkeypatch):
    monkeypatch.setenv("RISK_MAX_OPEN", "12")
    buy = E.Event(kind="BUY", price=1.0, regime="A")
    assert E._apply_max_open_gate(buy, 11, max_open=E._risk_max_open()).kind == "BUY"
    assert E._apply_max_open_gate(buy, 12, max_open=E._risk_max_open()).kind == "NOTE"
    monkeypatch.delenv("RISK_MAX_OPEN")
    assert E._apply_max_open_gate(buy, 12, max_open=E._risk_max_open()).kind == "BUY"