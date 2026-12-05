# K232 kill elevated engine - fallback schtasks /End lalu kill by PID
$ErrorActionPreference = "SilentlyContinue"
$LOG = "D:\bots\trenches-solana\logs\k232_restart.log"
$ts = Get-Date -Format 'HH:mm:ss'
"[$ts] K232 restart mulai" | Out-File $LOG -Encoding ascii

schtasks /End /TN "TrenchesLivePaperSOL" | Out-Null
Start-Sleep -Seconds 3

foreach ($pid2 in 9980, 21656) {
    $pr = Get-Process -Id $pid2 -ErrorAction SilentlyContinue
    if ($pr) {
        try {
            $pr.Kill()
            "[$ts] killed $pid2" | Out-File $LOG -Append -Encoding ascii
        } catch {
            "[$ts] kill $pid2 GAGAL" | Out-File $LOG -Append -Encoding ascii
        }
    } else {
        "[$ts] $pid2 sudah mati" | Out-File $LOG -Append -Encoding ascii
    }
}
Start-Sleep -Seconds 2
$alive = Get-Process -Id 9980 -ErrorAction SilentlyContinue
if ($alive) {
    "[$ts] 9980 MASIH HIDUP" | Out-File $LOG -Append -Encoding ascii
} else {
    "[$ts] 9980 mati" | Out-File $LOG -Append -Encoding ascii
}
$alive2 = Get-Process -Id 21656 -ErrorAction SilentlyContinue
if ($alive2) {
    "[$ts] 21656 MASIH HIDUP" | Out-File $LOG -Append -Encoding ascii
} else {
    "[$ts] 21656 mati" | Out-File $LOG -Append -Encoding ascii
}
Get-Content $LOG -Tail 4
