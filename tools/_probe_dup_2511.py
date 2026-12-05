# Cek duplikasi BUY (gejala instance dobel) + uptime proses regime_live
import csv, time, subprocess, json
from collections import defaultdict

J = r"D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
buys = []
with open(J, newline='', encoding='utf-8') as f:
    for r in csv.DictReader(f):
        if r['event_kind'].upper() == 'BUY':
            try: buys.append((int(float(r['ts'])), r['token']))
            except Exception: pass

# duplikat: token sama, BUY ulang < 120 detik
dup = 0; examples = []
for i in range(1, len(buys)):
    if buys[i][1] == buys[i-1][1] and buys[i][0] - buys[i-1][0] < 120:
        dup += 1
        if len(examples) < 5:
            examples.append((time.strftime('%d/%m %H:%M:%S', time.localtime(buys[i][0])), buys[i][1][:12]))
print(f"BUY total={len(buys)} duplikat<120s={dup}")
for e in examples: print('  dup:', e)

# BUY berjejer persis detik sama (2 instance menulis baris sama)
ts_count = defaultdict(int)
for ts, tok in buys: ts_count[ts] += 1
same_ts = sum(1 for c in ts_count.values() if c > 1)
print(f"BUY dgn ts persis sama (n>1 per ts) = {same_ts}")

# uptime proses
cmd = ['powershell', '-NoProfile', '-Command',
       "Get-CimInstance Win32_Process -Filter \"Name like '%python%'\" | Where-Object {$_.CommandLine -like '*regime_live*'} | Select-Object ProcessId,CreationDate | ConvertTo-Json -Compress"]
out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
try:
    data = json.loads(out) if out.strip() else []
    if isinstance(data, dict): data = [data]
    for p in data:
        cd = p.get('CreationDate', '')
        print(f"PID {p.get('ProcessId')} start={cd}")
except Exception as e:
    print('uptime parse err:', e, out[:200])
