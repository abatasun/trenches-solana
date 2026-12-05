# Duplikat log: kapan terakhir terjadi? (jitter detik beda = loop biasa; persis sama = dobel)
from collections import Counter
import re
p = r"D:/bots/trenches-playbook-bot/logs/regime_live.log"
lines = []
with open(p, encoding='utf-8', errors='ignore') as f:
    for l in f:
        l = l.rstrip()
        if l.strip(): lines.append(l)
# baris berformat [HH:MM] pesan sama persis berturut-turut = gejala dobel
adj_dup = 0; last_adj = None
for i in range(1, len(lines)):
    if lines[i] == lines[i-1] and re.match(r'^\[\d{2}:\d{2}\]', lines[i]):
        adj_dup += 1; last_adj = lines[i]
print(f"adjacent identical [HH:MM] lines = {adj_dup}")
print("last:", (last_adj or '-')[:150])
