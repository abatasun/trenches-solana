# Duplikat adjacent terakhir = kapan? Petakan lewat marker tanggal dari journal epoch.
# Log regime_live tidak ada tanggal -> pakai anchor: hitung posisi baris vs rotasi.
# Simpler: parse semua adjacent dup lines, ambil yang TERAKHIR, cari BUY/SELL terdekat di log utk anchor waktu.
import re
p = r"D:/bots/trenches-playbook-bot/logs/regime_live.log"
lines = open(p, encoding='utf-8', errors='ignore').read().splitlines()
last_dup_idx = None
for i in range(1, len(lines)):
    if lines[i] == lines[i-1] and re.match(r'^\[\d{2}:\d{2}\]', lines[i]):
        last_dup_idx = i
print("last dup idx:", last_dup_idx, "of", len(lines))
# tampilkan 3 baris [HH:MM] BUY/SELL/NOTE setelah idx utk anchor kasar
if last_dup_idx:
    shown = 0
    for j in range(last_dup_idx, min(len(lines), last_dup_idx + 4000)):
        if re.match(r'^\[\d{2}:\d{2}\] .*(BUY|SELL|NOTE)', lines[j]):
            print("anchor:", lines[j][:130])
            shown += 1
            if shown >= 3: break
