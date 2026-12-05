# Cek posisi TERBUKA sekarang (file state dgn status open) + regime-nya
import os, json, time
D = r"D:/bots/trenches-playbook-bot/logs/regime_state"
open_pos = []
cut = time.time() - 14*86400
for f in os.listdir(D):
    p = os.path.join(D, f)
    try:
        if os.path.getmtime(p) < cut: continue
        d = json.load(open(p, encoding='utf-8'))
    except Exception:
        continue
    if isinstance(d, dict) and d.get('status') in ('open', 'OPEN', 'active', None):
        # heuristic: file mtime segar + ada entry_px tanpa exit
        if d.get('entry_px') and not d.get('exit_ts') and not d.get('closed_ts'):
            open_pos.append((f[:14], d.get('regime'), d.get('trail_pct'), d.get('tier_trail_pinned'), time.strftime('%d/%m %H:%M', time.localtime(os.path.getmtime(p)))))
print(f"kandidat posisi open (state segar 14 hari): {len(open_pos)}")
for o in open_pos[:15]:
    print(o)
