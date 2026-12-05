# K92b / K92b2 — harga SELL harus JUJUR (anti fill phantom di jurnal).
#
# Sejarah:
#   K92b  : live px junk (feed salah) → fallback harga bar.
#   K92b2 : fallback bar TIDAK diperiksa → bila bar juga junk, jurnal mencatat
#           outcome phantom. Bukti nyata: token 0x385f4f 09/10 12:56 —
#           entry $0.012097, live 236x → "bar fallback" $2.8568 (juga 236x)
#           → jurnal SELL usd=+235.154,19 di baris 18446. Seluruh "profit"
#           all-time bot karenanya artefak.
#   Fix   : guard diekstrak ke fungsi murni `_k92b_exit_px` dan bar pun diuji;
#           live+bar junk → outcome 0% (SUSPECT), tidak ditulis sebagai profit.
#
# Tes ini memanggil FUNGSI ASLI dari engine (bukan replika logika), jadi
# perubahan perilaku di engine akan terdeteksi.
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from regime.engine import _UNIT_BAND, _k92b_exit_px, _exit_unit_net  # noqa: E402

BAND = _UNIT_BAND


def test_band_matches_k43():
    assert BAND == 50.0


def test_default_band_mengikuti_unit_band():
    """band=0 (default) harus berarti pakai _UNIT_BAND."""
    # ratio 49x → masih diterima (di bawah 50)
    px, pct, tag, _ = _k92b_exit_px(0.001, 0.049, 0.0012)
    assert tag == "live" and abs(pct - 4800.0) < 1e-6
    # ratio 51x → live ditolak
    px, pct, tag, det = _k92b_exit_px(0.001, 0.051, 0.0012)
    assert tag == "bar" and abs(det - 51.0) < 0.01


def test_revenue_junk_rejected_bar_dipakai():
    # entry $0.00258, live feed $1.82 (706x) → REJECTED, bar $0.0236 dipakai
    px, pct, tag, det = _k92b_exit_px(0.00258, 1.82, 0.0236)
    assert tag == "bar" and det > 50
    assert abs(px - 0.0236) < 1e-12
    assert abs(pct - 814.7) < 1.0  # bar-based, bukan +705918%


def test_normal_tp_accepted():
    px, pct, tag, det = _k92b_exit_px(0.001, 0.00139, 0.0012)
    assert tag == "live" and det is None
    assert abs(pct - 39.0) < 0.1


def test_crash_junk_rejected():
    # feed mati / salah pool: live 0.0009x entry → junk, bar dipakai
    px, pct, tag, det = _k92b_exit_px(0.001, 0.0000009, 0.0008)
    assert tag == "bar" and det < 0.02
    assert abs(pct - (-20.0)) < 1e-6


def test_k92b2_bar_junk_juga_ditolak_kasus_0x385f4f():
    """REGRESI kasus nyata 09/10 12:56 — live DAN bar 236x → outcome 0%."""
    entry, junk = 0.012097, 2.85686836
    px, pct, tag, det = _k92b_exit_px(entry, junk, junk)
    assert tag == "suspect"
    assert pct == 0.0                      # tidak ada phantom +23515%
    assert px == entry                     # harga netral, bukan 2.8568
    assert abs(det - 236.1) < 0.5


def test_k92b2_bar_junk_turun_searah():
    """Bar ambruk (unit salah arah lain) juga harus ditolak."""
    px, pct, tag, det = _k92b_exit_px(0.01, 0.000001, 0.000002)
    assert tag == "suspect" and pct == 0.0 and det < 0.02


def test_entry_tak_valid_tidak_bikin_profit():
    px, pct, tag, _ = _k92b_exit_px(0.0, 5.0, 5.0)
    assert tag == "suspect" and pct == 0.0


# ---------------- B2 [09/10]: jaring unit utk exit TANPA _live_px ----------------
# K92b2 hanya jalan bila st._live_px ada. Jalur bar-based / lane shadow menulis
# ev.price apa adanya → CREORA (0,016712 → 0,00000386 = -99,98%) lolos ke
# regime_shadow_journal.csv. _exit_unit_net menutup jalur itu (idempotent).


def test_b2_px_wajar_tidak_diubah():
    """px wajar → "ok" + pct None (pemanggil TIDAK boleh mengubah outcome)."""
    px, pct, tag, det = _exit_unit_net(0.001, 0.0012, 0.0013)
    assert tag == "ok" and pct is None and px == 0.0012 and det is None


def test_b2_px_junk_bar_dipakai():
    px, pct, tag, det = _exit_unit_net(0.001, 0.0000009, 0.0008)
    assert tag == "bar" and det < 0.02
    assert abs(px - 0.0008) < 1e-12 and abs(pct - (-20.0)) < 1e-6


def test_b2_creora_px_dan_bar_junk_suspect():
    """REGRESI CREORA: entry $0,016712 → exit $0,00000386 (bar pun junk) → 0%."""
    entry, junk = 0.016712, 0.00000386
    px, pct, tag, det = _exit_unit_net(entry, junk, junk)
    assert tag == "suspect" and pct == 0.0 and px == entry
    assert det < 0.001


def test_b2_tanpa_entry_tidak_mengubah_apa_pun():
    for e in (None, 0.0, -1.0):
        px, pct, tag, _ = _exit_unit_net(e, 0.00000386, 0.5)
        assert tag == "ok" and pct is None and px == 0.00000386


def test_b2_junk_arah_sebaliknya_juga_ketangkap():
    """px 51x → ditolak; bar 49x → masih sah (konsisten band K43)."""
    px, pct, tag, det = _exit_unit_net(0.001, 0.051, 0.049)
    assert tag == "bar" and abs(det - 51.0) < 0.01
    assert abs(pct - 4800.0) < 1e-6
