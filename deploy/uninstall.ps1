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

# Scheduled tasks
try {
    Stop-ScheduledTask -TaskName "AppSalesBackend" -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName "AppSalesBackend" -Confirm:$false -ErrorAction SilentlyContinue
    Stop-ScheduledTask -TaskName "AppSalesTunnel" -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName "AppSalesTunnel" -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled tasks."
} catch {}

# Cloudflare tunnel service - ask first: the PC may use it for something else
try {
    $svc = Get-Service -Name "cloudflared" -ErrorAction SilentlyContinue
    if ($svc) {
        $removeTunnel = Read-Host "Also remove the Cloudflare tunnel service (cloudflared)? Answer N if this PC uses it for something else [y/N]"
        if ($removeTunnel -match '^[yY]') {
            Stop-Service -Name "cloudflared" -Force -ErrorAction SilentlyContinue
            $cfExe = Join-Path $Root "cloudflared-bin\cloudflared.exe"
            if (Test-Path $cfExe) { & $cfExe service uninstall 2>$null }
            Write-Host "Removed Cloudflare tunnel service."
        } else {
            Write-Host "Cloudflare tunnel service kept."
        }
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
