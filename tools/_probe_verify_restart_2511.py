# Verifikasi pasca-restart: proses hidup + log mengalir + jurnal bertambah
import subprocess, json, time, os

cmd = ['powershell', '-NoProfile', '-Command',
       "Get-CimInstance Win32_Process -Filter \"Name like '%python%'\" | "
       "Where-Object {$_.CommandLine -like '*regime_live*'} | "
       "Select-Object ProcessId,CreationDate | ConvertTo-Json -Compress"]
out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
try:
    data = json.loads(out) if out.strip() else []
    if isinstance(data, dict): data = [data]
    print(f"engine procs: {len(data)}")
    for p in data:
        print("  PID", p.get('ProcessId'), "start", p.get('CreationDate'))
except Exception as e:
    print("parse err:", e, out[:200])

log = r"D:/bots/trenches-playbook-bot/logs/regime_live.log"
j = r"D:/bots/trenches-playbook-bot/logs/regime_journal.csv"
print("log mtime age (s):", round(time.time() - os.path.getmtime(log), 0))
print("journal mtime age (s):", round(time.time() - os.path.getmtime(j), 0))
tail = open(log, encoding='utf-8', errors='ignore').read().splitlines()[-4:]
for l in tail: print("  |", l[:140])
