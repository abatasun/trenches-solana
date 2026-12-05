$ErrorActionPreference = "SilentlyContinue"
$LOG = "D:\bots\trenches-solana\logs\k232_restart.log"
$ts = Get-Date -Format 'HH:mm:ss'
foreach ($pid2 in 9980, 21656) {
    $pr = Get-Process -Id $pid2 -ErrorAction SilentlyContinue
    if ($pr) {
        $pr.Kill()
        "[$ts] elevated killed $pid2" | Out-File $LOG -Append -Encoding ascii
    } else {
        "[$ts] $pid2 sudah mati" | Out-File $LOG -Append -Encoding ascii
    }
}
Start-Sleep -Seconds 1
$a = Get-Process -Id 9980 -ErrorAction SilentlyContinue
$b = Get-Process -Id 21656 -ErrorAction SilentlyContinue
if (-not $a -and -not $b) {
    "[$ts] VERIFIKASI: engine lama mati semua" | Out-File $LOG -Append -Encoding ascii
} else {
    "[$ts] VERIFIKASI GAGAL: masih ada yang hidup" | Out-File $LOG -Append -Encoding ascii
}
