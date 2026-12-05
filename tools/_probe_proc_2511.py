# Cek proses python yang jalan (cmdline) + state mode engine via file RUN/flag
import subprocess, json, os, glob

# 1) Process list via PowerShell single-quoted safe
cmd = ['powershell', '-NoProfile', '-Command',
       "Get-CimInstance Win32_Process -Filter \"Name like '%python%'\" | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"]
try:
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
    data = json.loads(out) if out.strip() else []
    if isinstance(data, dict): data = [data]
    for p in data:
        print(p.get('ProcessId'), '::', (p.get('CommandLine') or '')[:160])
except Exception as e:
    print('proc-list error:', e)

print('=' * 40)
# 2) Engine flags/state files
base = r'D:/bots/trenches-playbook-bot'
for pat in ['data/*mode*', 'data/*gate*', 'data/*open*', 'data/regime*', '*.flag', 'logs/*flag*']:
    for f in glob.glob(os.path.join(base, pat))[:10]:
        print(f, os.path.getsize(f))
