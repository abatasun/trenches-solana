"""k92_check.py — READ-ONLY: ablasi K92 (C night gate) & redundansinya vs K90.

Memakai loader/semantik dari tools/gate_ablation.py (entry-based, tanpa look-ahead).
Fokus lane C_POSTPUMP: tabulasi 2x2 (K90 x K92) + varian gate + split bulan.
"""
import sys

sys.path.insert(0, "D:/bots/trenches-playbook-bot/tools")
import gate_ablation as ga                                        # noqa: E402

NIGHT = lambda t: (t["h"] >= ga.NIGHT_START or t["h"] < ga.NIGHT_END)


def met(g):
    return ga.met(g)


def main():
    tr = [t for t in ga.load() if t["lane"] == "C_POSTPUMP"]
    print("lane C_POSTPUMP: %d trade (dipasangkan)" % len(tr))
    cov = sum(1 for t in tr if t["dh"] is not None)
    print("  cakupan holders_delta: %d/%d | mcap: %d/%d"
          % (cov, len(tr), sum(1 for t in tr if t["mcap"] is not None), len(tr)))
    print("\n--- varian gate (C) ---")
    print("  tanpa gate        %s" % met(tr))
    print("  K90 saja          %s" % met([t for t in tr if not ga.k90(t)]))
    print("  K92 saja          %s" % met([t for t in tr if not NIGHT(t)]))
    print("  K90+K92 (live)    %s" % met([t for t in tr if not (ga.k90(t) or NIGHT(t))]))
    print("\n--- tabulasi 2x2 (yang DIBLOKIR) ---")
    cells = (("K90 lolos + K92 lolos", lambda t: (not ga.k90(t)) and (not NIGHT(t))),
             ("K90 lolos + K92 BLOKIR (malam)", lambda t: (not ga.k90(t)) and NIGHT(t)),
             ("K90 BLOKIR + K92 lolos", lambda t: ga.k90(t) and (not NIGHT(t))),
             ("K90 BLOKIR + K92 BLOKIR", lambda t: ga.k90(t) and NIGHT(t)))
    for name, pred in cells:
        g = [t for t in tr if pred(t)]
        print("  %-32s %s" % (name, met(g)))
    print("\n--- split bulan (K92: diloloskan) ---")
    for mon in ("2026-09", "2026-10"):
        sub = [t for t in tr if t["mon"] == mon]
        print("  %s  semua %s" % (mon, met(sub)))
        print("  %s  K92 kept %s" % (" " * len(mon), met([t for t in sub if not NIGHT(t)])))


if __name__ == "__main__":
    main()
