# -*- coding: utf-8 -*-
"""K80 regression tests — journal validator (bug inflasi 100x 17/09)."""
import pytest
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
from journal_validator import validate_journal, MAX_ABS_OUTCOME, CAPITAL


def _sell(outcome, usd, symbol="TST"):
    return {"event_kind": "SELL", "outcome_pct": outcome, "usd": usd, "symbol": symbol}


def _buy(usd=1000.0):
    return {"event_kind": "BUY", "outcome_pct": "", "usd": usd, "symbol": "TST"}


class TestContract:
    def test_sell_usd_is_signed_pnl(self):
        """Kontrak: SELL usd = PnL signed. outcome +477% → usd ≈ +$4770."""
        rows = [_buy(), _sell(477.3, 4773.0)]
        rep = validate_journal(rows)
        assert rep["contract_violations"] == []
        assert rep["summary"]["pnl_usd"] == 4773.0

    def test_outlier_outcome_gt_10000_skipped(self):
        """K71e parity: |outcome| > 10000 = corruption → skip + counter."""
        rows = [_buy(), _sell(65445.0, 654450.0, "PUMP"), _sell(10.0, 100.0)]
        rep = validate_journal(rows)
        assert rep["skipped_outlier"] == 1
        assert rep["summary"]["n"] == 1  # hanya sell 10% yang dihitung

    def test_contract_violation_detected(self):
        """SELL usd TIDAK ≈ outcome/100×capital → violation."""
        rows = [_buy(), _sell(100.0, 50000.0)]  # 100% dari $1000 = $1000, bukan $50K
        rep = validate_journal(rows)
        assert len(rep["contract_violations"]) == 1
        assert rep["contract_violations"][0]["implied_capital"] == 50000.0

    def test_note_and_buy_ignored(self):
        """BUY/NOTE tidak masuk perhitungan SELL."""
        rows = [_buy(), {"event_kind": "NOTE", "outcome_pct": "", "usd": 0, "symbol": "X"}]
        rep = validate_journal(rows)
        assert rep["sells"] == 0
        assert rep["summary"]["n"] == 0

    def test_sell_tanpa_outcome_dihitung_cacat(self):
        """[10/10] SELL tanpa outcome_pct (FAMI $0) = baris cacat, bukan close."""
        rows = [_buy(), {"event_kind": "SELL", "outcome_pct": "", "usd": 0.0,
                         "symbol": "FAMI", "entry_cost_pct": "0.32",
                         "exit_cost_pct": "1.05"},
                _sell(50.0, 500.0)]
        rep = validate_journal(rows)
        assert rep["degenerate_rows"] == 1
        assert rep["summary"]["n"] == 1
        assert rep["summary"]["cost_usd"] == 35.0   # baris sehat tanpa ec/xc → fallback 3,5%

    def test_pf_calculation(self):
        """PF = gross_win / gross_loss."""
        rows = [_buy(), _sell(50.0, 500.0), _sell(-25.0, -250.0), _sell(-25.0, -250.0)]
        rep = validate_journal(rows)
        assert rep["summary"]["profit_factor"] == 1.0
        assert rep["summary"]["pnl_usd"] == 0.0

    def test_no_losses_pf_is_none(self):
        """Semua win, tidak ada loss → PF None (bukan inf)."""
        rows = [_buy(), _sell(50.0, 500.0)]
        rep = validate_journal(rows)
        assert rep["summary"]["profit_factor"] is None

    def test_winrate(self):
        rows = [_buy(), _sell(50.0, 500.0), _sell(30.0, 300.0), _sell(-25.0, -250.0)]
        rep = validate_journal(rows)
        assert rep["summary"]["winrate_pct"] == pytest.approx(66.7, abs=0.1)

    def test_inflation_bug_regressor(self):
        """REGRESSION bug 17/09: PnL TIDAK boleh = outcome × outcome/100×capital
        (inflasi ~100x). PnL harus = sum(usd) langsung."""
        rows = [_buy(), _sell(477.3, 4773.0), _sell(254.0, 2540.0)]
        rep = validate_journal(rows)
        # PnL benar = 4773 + 2540 = 7313 (bukan 47730 + 254000 = 301730)
        assert rep["summary"]["pnl_usd"] == 7313.0
        assert rep["summary"]["pnl_usd"] < 10000
