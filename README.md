# trenches-solana

Engine **regime SOL paper** — varian Solana dari trenches playbook
(repo saudara: [trenches-playbook-bot](https://github.com/abatasun/trenches-playbook-bot),
RH Chain 4663). Workflow riset sama: **prereg → vonis** per kode tugas K-serie,
jurnal keputusan ada di history commit.

- **K232** — feed GeckoTerminal (GT) dengan budget, pacing, dan anti-senyap
  (feed mati terdeteksi, bukan diam)
- **K226** — vonis preregistrasi (ide ditulis dulu, diuji OOS, baru dinilai)
- Infra warisan K94/K95/K104/K189 (regime machine, journal, guard)

> ⚠️ **Research / paper only.** Tidak ada key pribadi di repo —
> `.env*` di-ignore (lihat `.gitignore`), key diisi manual di `.env` lokal.

## Struktur

| Path | Isi |
|---|---|
| `src/regime/` | Mesin regime SOL (state machine, gate entry) |
| `src/trenches/` | Mesin playbook memecoin (checklist, security gate) |
| `src/follower/` | Paper follower + insider sniper + logwatcher |
| `src/lp_yield/` | Scanner yield LP (Krystal API) |
| `src/major_dip/` | Strategi major-dip |
| `tools/` | Util riset & ops (verify, backfill, restart) |
| `docs/` | Analisis & catatan eksperimen |
| `tests/` | Suite pytest |
| `_k2xx_*`, `scripts/` | Tooling ops satu-kali (kill/restart/diag per incident) |

## Menjalankan

```bash
python -m pytest -q          # suite penuh
python regime_live_sol.py    # engine live paper
# atau: RUN_SOLANA.bat (Task Scheduler)
```
