# Deteksi baris log duplikat persis (gejala instance dobel menulis 2x)
from collections import Counter
p = r"D:/bots/trenches-playbook-bot/logs/regime_live.log"
with open(p, encoding='utf-8', errors='ignore') as f:
    lines = [l.rstrip() for l in f if l.strip()]
c = Counter(lines)
dups = [(l, n) for l, n in c.items() if n > 1 and l.startswith('[')]
# fokus jam terakhir (09:0x)
recent_dup = [(l, n) for l, n in dups if '09:0' in l[:9]]
print(f"total lines={len(lines)} dup-pairs={len(dups)} dup-recent(09:0x)={len(recent_dup)}")
for l, n in recent_dup[:10]:
    print(f"  x{n}: {l[:140]}")
