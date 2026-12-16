# AppSales Backend toggle (desktop icon target).
# - Not running  -> press Enter to start in background (minimized)
# - Running      -> [R]estart / [S]top / [Enter] leave running
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py = Join-Path $Root ".venv\Scripts\python.exe"
$BackendDir = Join-Path $Root "backend"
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
    $argList = @(
        "-m", "uvicorn", "app.main:app",
        "--app-dir", $BackendDir,
        "--host", "127.0.0.1", "--port", "$Port"
    )
    # pythonw.exe = windowless launch (no black console). Falls back to python.exe.
    $PyW = Join-Path (Split-Path $Py) "pythonw.exe"
    $launchExe = if (Test-Path $PyW) { $PyW } else { $Py }
    Start-Process $launchExe -ArgumentList $argList -WorkingDirectory $Root `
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
        if (-not (Test-Path $Py)) {
            Write-Host "Python environment not found. Run START-HERE.bat first to install."
            break
        }
        Start-Backend
        break
    }
}

Write-Host ""
Read-Host "Press Enter to close"
