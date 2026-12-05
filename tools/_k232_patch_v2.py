# -*- coding: utf-8 -*-
"""[K232-v2 05/12] Patch anti-senyap level-2: blok K232 ternyata masih tak
terlihat (0 log di 10+ cycle). Tambah: (1) print masuk-blok, (2) except luar
log. Jalankan SEBELUM engine restart berikutnya."""
import io
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")
PATH = "src/regime/engine.py"
src = open(PATH, encoding="utf-8").read()

old = "                from .shadow_bs_fetch import _gt_get_json, _gt_parse_ts"
new = ("                from .shadow_bs_fetch import _gt_get_json, _gt_parse_ts\n"
       "                print(f\"[{time.strftime('%H:%M')}] [K232] blok GT feed \"\n"
       "                      f\"aktif (budget={os.environ.get('GT_CALL_BUDGET', '3')})\")")
assert src.count(old) == 1, f"anchor1 count={src.count(old)}"
src = src.replace(old, new)

old2 = """                          f"(429/pacing/empty — fail-open, budget={_gt_budget})")
            except Exception:
                pass"""
new2 = """                          f"(429/pacing/empty — fail-open, budget={_gt_budget})")
            except Exception as _e232:
                print(f"[{time.strftime('%H:%M')}] [K232] blok GT feed EXCEPT "
                      f"luar (fail-open): {str(_e232)[:90]}")"""
assert src.count(old2) == 1, f"anchor2 count={src.count(old2)}"
src = src.replace(old2, new2)

open(PATH, "w", encoding="utf-8").write(src)
import ast
ast.parse(open(PATH, encoding="utf-8").read())
print("patch v2 OK + syntax valid")
