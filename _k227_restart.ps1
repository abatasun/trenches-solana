# K227 restart helper - kill python regime_live_sol (elevated), bat loop auto-restarts
$ErrorActionPreference = "SilentlyContinue"
$LOG = "D:\bots\trenches-solana\logs\k227_restart.log"
$ts = Get-Date -Format 'HH:mm:ss'
"[$ts] K227 restart mulai" | Out-File $LOG -Encoding ascii

$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'regime_live_sol' }
foreach ($p in $procs) {
    $ts = Get-Date -Format 'HH:mm:ss'
    "[$ts] kill PID $($p.ProcessId): $($p.CommandLine)" | Out-File $LOG -Append -Encoding ascii
    Stop-Process -Id $p.ProcessId -Force
}
$ts = Get-Date -Format 'HH:mm:ss'
if (-not $procs) {
    "[$ts] NO regime_live_sol process found" | Out-File $LOG -Append -Encoding ascii
} else {
    "[$ts] killed $($procs.Count) process(es) - bat loop restarts with K227 code" | Out-File $LOG -Append -Encoding ascii
}
