# AppSales Backend toggle (desktop icon target).
# - Not running  -> press Enter to start in background (minimized)
# - Running      -> [R]estart / [S]top / [Enter] leave running
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Exe = Join-Path $Root "backend-exe\AppSalesBackend.exe"
$Port = 8010

function Get-BackendPid {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($conn) { return $conn.OwningProcess }
    return $null
}

function Start-Backend {
    $logOut = Join-Path $Root "backend.log"
    $logErr = Join-Path $Root "backend.err.log"
    $argList = @("serve", "--host", "127.0.0.1", "--port", "$Port")
    Start-Process $Exe -ArgumentList $argList -WorkingDirectory $Root `
        -WindowStyle Hidden `
        -RedirectStandardOutput $logOut -RedirectStandardError $logErr
    for ($i = 0; $i -lt 15; $i++) {
        Start-Sleep -Seconds 1
        if (Get-BackendPid) {
            Write-Host "Backend started (port $Port)."
            return
        }
    }
    Write-Host "Backend did not start - read backend.log / backend.err.log in this folder for the error."
}

while ($true) {
    $pidNow = Get-BackendPid
    if ($pidNow) {
        Write-Host "AppSales Backend is RUNNING (PID $pidNow, port $Port)."
        $choice = Read-Host "[R]estart  [S]top  [Enter] keep running and close"
        if ($choice -match '^[rR]') {
            Stop-Process -Id $pidNow -Force -ErrorAction SilentlyContinue
            Start-Sleep -Seconds 2
            Start-Backend
            break
        } elseif ($choice -match '^[sS]') {
            Stop-Process -Id $pidNow -Force -ErrorAction SilentlyContinue
            Write-Host "Backend stopped."
            break
        } else {
            break
        }
    } else {
        Write-Host "AppSales Backend is NOT running."
        $choice = Read-Host "[Enter] Start now  [n] close"
        if ($choice -match '^[nN]') { break }
        if (-not (Test-Path $Exe)) {
            Write-Host "Backend not found. Run START-HERE.bat first to install."
            break
        }
        Start-Backend
        break
    }
}

Write-Host ""
Read-Host "Press Enter to close"
