# AppSales backend uninstaller (Windows).
# Stops and removes the backend service, tunnel service, shortcuts.
# Asks before deleting data (database/.env) or the whole install folder.
$ErrorActionPreference = "SilentlyContinue"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host ""
Write-Host "  AppSales Uninstall"
Write-Host "  ------------------"
Write-Host "  This stops the backend and removes its services and shortcuts."
Write-Host ""

# Stop processes currently listening on 8010
try {
    $conn = Get-NetTCPConnection -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) {
        Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
        Write-Host "Stopped backend process."
    }
} catch {}

# Scheduled task
try {
    Stop-ScheduledTask -TaskName "AppSalesBackend" -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName "AppSalesBackend" -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled task."
} catch {}

# Cloudflare tunnel service: removed locally. The tunnel record itself
# stays in the vendor's Cloudflare account (delete it there if needed).
try {
    $svc = Get-Service -Name "cloudflared" -ErrorAction SilentlyContinue
    $cfCandidates = @(
        (Join-Path $Root "cloudflared-bin\cloudflared.exe"),
        (Join-Path $env:ProgramFiles "cloudflared\cloudflared.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "cloudflared\cloudflared.exe")
    ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if (-not $cfCandidates) {
        $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
        if ($cmd) { $cfCandidates = $cmd.Source }
    }
    $cfExe = $cfCandidates
    if ($svc -or $cfExe) {
        if ($svc) { Stop-Service -Name "cloudflared" -Force -ErrorAction SilentlyContinue }
        if ($cfExe) { & $cfExe service uninstall 2>$null }
        Write-Host "Removed Cloudflare tunnel service."
    }
} catch {}

# Shortcuts
$desktopLnk = Join-Path $env:USERPROFILE "Desktop\AppSales Backend.lnk"
$startupLnk = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup\AppSales Backend.lnk"
Remove-Item $desktopLnk -Force -ErrorAction SilentlyContinue
Remove-Item $startupLnk -Force -ErrorAction SilentlyContinue
Write-Host "Removed desktop/startup shortcuts."

$answer = Read-Host "Also delete all AppSales data (database, .env, logs)? [y/N]"
$dataFiles = @("dev.db", "dev.db-wal", "dev.db-shm", ".env", "backend.log", "backend.err.log")
if ($answer -match '^[yY]') {
    foreach ($f in $dataFiles) {
        Remove-Item (Join-Path $Root $f) -Force -ErrorAction SilentlyContinue
    }
    Write-Host "Data deleted."
    $folderAnswer = Read-Host "Also delete the whole AppSales folder ($Root)? [y/N]"
    if ($folderAnswer -match '^[yY]') {
        $tempCopy = Join-Path $env:TEMP "appsales-uninstall-finisher.ps1"
        @"
Set-Location `$env:TEMP
Start-Sleep -Seconds 2
Remove-Item -Recurse -Force "$Root" -ErrorAction SilentlyContinue
"@ | Set-Content -Encoding ascii $tempCopy
        Start-Process powershell -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$tempCopy`"" -WindowStyle Hidden
        Write-Host "Folder delete scheduled: $Root will be removed:"
    }
} else {
    Write-Host "Data kept (dev.db / .env untouched). Delete them manually anytime to reset."
}

Write-Host ""
Write-Host "Uninstall complete. The backend will not start on boot anymore."
Read-Host "Press Enter to close"
