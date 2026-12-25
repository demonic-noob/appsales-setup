# AppSales backend installer (Windows).
# Asks for company details + optional TDL add-on file, auto-detects the
# TRN field and sales/VAT ledgers from Tally, writes .env, and installs
# the backend as a scheduled task on port 8010.
#
# Usage:  .\deploy\install.ps1 [-DryRun]
# Preset answers via env: APP_COMPANY TALLY_BASE_URL ADMIN_USERNAME
#                         ADMIN_PASSWORD TDL_PATH SALES_LEDGER VAT_LEDGER
param([switch]$DryRun)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Step([scriptblock]$Block, [string]$Label) {
    if ($DryRun) { Write-Host "[dry-run] $Label" } else { & $Block }
}

function Section([string]$Num, [string]$Title) {
    Write-Host ""
    Write-Host "  [$Num] $Title"
    Write-Host ("  " + ("-" * 56))
}
function Ok([string]$Text) { Write-Host "    [ok] $Text" }

# Run the tunnel as a HIDDEN background process via the AppSalesTunnel task.
# A raw scheduled-task action (or `service install` when their own cloudflared
# service already exists) would either fail or show a console window the
# customer might close - this launcher keeps it invisible and session-safe.
function Install-TunnelTask([string]$ExePath, [string[]]$TunnelArgs, [string]$Desc) {
    $launcher = Join-Path $Root "run-tunnel.ps1"
    $quoted = ($TunnelArgs | ForEach-Object { "'" + ($_ -replace "'", "''") + "'" }) -join ", "
    $content = @"
`$exe = '$ExePath'
`$argList = @($quoted)
Start-Process -FilePath `$exe -ArgumentList `$argList -WindowStyle Hidden
"@
    $content | Set-Content -Encoding ascii $launcher
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$launcher`""
    $triggers = @((New-ScheduledTaskTrigger -AtStartup), (New-ScheduledTaskTrigger -AtLogOn))
    $taskSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
    Register-ScheduledTask -TaskName "AppSalesTunnel" -Action $action -Trigger $triggers `
        -Settings $taskSettings -Description $Desc -Force | Out-Null
    Start-ScheduledTask -TaskName "AppSalesTunnel"
    Write-Host "Tunnel installed as hidden scheduled task 'AppSalesTunnel'."
}

$script:ForceAsk = $false
function Ask([string]$Var, [string]$Prompt, [string]$Default = "") {
    $current = [Environment]::GetEnvironmentVariable($Var)
    if ($script:ForceAsk) {
        if ($current) { $Default = $current }
        if ($DryRun) { return $Default }
        if ($Var -eq "ADMIN_PASSWORD") {
            $secure = Read-Host $Prompt -AsSecureString
            $answer = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto(
                [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
        } else {
            $answer = Read-Host "$Prompt [$Default]"
        }
        if ([string]::IsNullOrWhiteSpace($answer)) { $answer = $Default }
        return $answer
    }
    if ($current) { return $current }
    if ($DryRun) { return $Default }
    if ($Var -eq "ADMIN_PASSWORD") {
        $secure = Read-Host $Prompt -AsSecureString
        $answer = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto(
            [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
    } else {
        $answer = Read-Host "$Prompt [$Default]"
    }
    if ([string]::IsNullOrWhiteSpace($answer)) { $answer = $Default }
    return $answer
}

Write-Host ""
Write-Host "  ==========================================================="
Write-Host "   AppSales Setup"
Write-Host "   Phones connect through Cloudflare only - no LAN access."
Write-Host "  ==========================================================="
Write-Host ""
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "Note: for auto-start on boot + firewall setup, re-run this from PowerShell as Administrator."
    Write-Host "      (You can continue now and start manually with the desktop icon.)"
    Write-Host ""
}
while ($true) {
    $Company     = Ask "APP_COMPANY" "Your company name, exactly as it appears in Tally"
    $TallyUrl    = Ask "TALLY_BASE_URL" "Is Tally on this same computer? Press Enter for YES, or type its address like http://192.168.1.10:9000" "http://localhost:9000"
    $AdminUser   = Ask "ADMIN_USERNAME" "Choose an admin username" "admin"
    $AdminPass   = Ask "ADMIN_PASSWORD" "Choose an admin password (at least 12 characters)"

    if (-not $Company) { Write-Host "Company name is required - please type it again."; $script:ForceAsk = $true; continue }
    if ($AdminPass.Length -lt 12) { Write-Host "Admin password must be at least 12 characters - please try again."; $script:ForceAsk = $true; continue }

    Write-Host ""
    Write-Host "Please double-check:"
    Write-Host "  Company:  $Company"
    Write-Host "  Tally at: $TallyUrl"
    Write-Host "  Admin:    $AdminUser"
    Write-Host ""
    if ($DryRun) { break }
    $confirm = Read-Host "Continue with these? (Enter = yes, n = go back and change)"
    if ($confirm -match '^[nN]') {
        $env:APP_COMPANY = $Company; $env:TALLY_BASE_URL = $TallyUrl
        $env:ADMIN_USERNAME = $AdminUser; $env:ADMIN_PASSWORD = $AdminPass
        $script:ForceAsk = $true
        Write-Host "Okay - answer again (press Enter to keep the current value shown)."
        continue
    }
    break
}
$script:ForceAsk = $false
# Cloudflare tunnel only - the backend never listens on the LAN.
$BindHost = "127.0.0.1"
$env:TALLY_COMPANY = $Company
$env:TALLY_BASE_URL = $TallyUrl

Section "1/6" "Preparing the computer"
$ExeDir = Join-Path $Root "backend-exe"
$Exe = Join-Path $ExeDir "AppSalesBackend.exe"
if (-not (Test-Path $Exe)) {
    $BackendZipUrl = if ($env:APPSALES_BACKEND_ZIP_URL) { $env:APPSALES_BACKEND_ZIP_URL } else { "https://github.com/demonic-noob/appsales-setup/releases/latest/download/AppSalesBackend-win.zip" }
    $usbZip = if ($PSScriptRoot) { Join-Path $PSScriptRoot "AppSalesBackend-win.zip" } else { $null }
    if ($DryRun) {
        if ($usbZip -and (Test-Path $usbZip)) {
            Write-Host "[dry-run] would use $usbZip and extract it to $ExeDir"
        } else {
            Write-Host "[dry-run] would download $BackendZipUrl and extract it to $ExeDir"
        }
    } else {
        if ($usbZip -and (Test-Path $usbZip)) {
            Write-Host "Using the backend package from the installer stick (no download)."
            $BackendZip = $usbZip
        } else {
            Write-Host "Downloading the backend..."
            $BackendZip = Join-Path $env:TEMP "AppSalesBackend-win.zip"
            Invoke-WebRequest $BackendZipUrl -OutFile $BackendZip
        }
        if (Test-Path $ExeDir) { Remove-Item $ExeDir -Recurse -Force }
        New-Item -ItemType Directory -Force $ExeDir | Out-Null
        Expand-Archive $BackendZip -DestinationPath $ExeDir -Force
        if ($BackendZip -ne $usbZip) { Remove-Item $BackendZip -Force }
        if (-not (Test-Path $Exe)) {
            throw "Backend package failed (internet connection required if the stick has no AppSalesBackend-win.zip)."
        }
        Ok "Backend ready: $Exe"
    }
}

Section "2/6" "Checking your Tally setup"
$TrnField = "VATTINNUMBER"
# Auto-discover TDL add-on files instead of asking for a path.
$TdlFiles = @()
if ($env:TDL_PATH -and (Test-Path $env:TDL_PATH)) { $TdlFiles += (Resolve-Path $env:TDL_PATH).Path }
$TallyDirs = @(
    "C:\TallyPrime",
    "C:\Tally",
    "C:\Tally.ERP9",
    (Join-Path $env:ProgramFiles "TallyPrime"),
    (Join-Path ${env:ProgramFiles(x86)} "TallyPrime"),
    (Join-Path ${env:ProgramFiles(x86)} "Tally.ERP9"),
    (Join-Path $env:APPDATA "TallyPrime"),
    (Join-Path $env:LOCALAPPDATA "TallyPrime"),
    (Join-Path $env:USERPROFILE "Documents\TallyPrime"),
    (Join-Path $env:USERPROFILE "Desktop"),
    (Join-Path $env:USERPROFILE "Downloads"),
    (Join-Path $env:USERPROFILE "Documents")
)
foreach ($dir in $TallyDirs) {
    if ($dir -and (Test-Path $dir)) {
        $TdlFiles += Get-ChildItem -Path $dir -Filter *.tdl -Recurse -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty FullName
    }
}
$TdlFiles = @($TdlFiles | Where-Object { $_ } | Select-Object -Unique)
if ($TdlFiles.Count -gt 0) {
    Write-Host "Found TDL file(s):"
    $TdlFiles | ForEach-Object { Write-Host "  $_" }
} else {
    Write-Host "No Tally add-on (TDL) files found in the usual folders."
    if (-not $DryRun) {
        $typed = Read-Host "Path to your TDL file (Enter to skip and use standard fields)"
        if ($typed -and (Test-Path $typed)) {
            $TdlFiles += (Resolve-Path $typed).Path
        } elseif ($typed) {
            Write-Host "  That path does not exist - using standard fields."
        }
    }
}
$detectOut = ""
if (-not $DryRun) {
    $prevEAP = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $detectOut = & $Exe detect-trn @TdlFiles 2>$null | Out-String
    $ErrorActionPreference = $prevEAP
}
$winner = ($detectOut -split "`n" | Where-Object { $_ -match '^WINNER:' } | Select-Object -First 1)
if ($winner) { $TrnField = ($winner -split ':')[1].Trim() }
if ($winner) {
    Write-Host "Tax numbers (TRN) will sync automatically."
} else {
    Write-Host "Note: TRN field auto-detection found nothing (is Tally open with the company loaded?)."
    Write-Host "      Defaults will be used - re-run tools\detect_trn_field.py later to confirm."
}

Section "3/6" "Finding your sales and VAT ledgers in Tally"
$ledgerOut = ""
if (-not $DryRun) {
    $prevEAP = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $ledgerOut = & $Exe detect-ledgers 2>$null | Out-String
    $ErrorActionPreference = $prevEAP
}
$salesCandidate = ([regex]::Match($ledgerOut, 'SALES_CANDIDATE=(.*)')).Groups[1].Value.Trim()
$vatCandidate = ([regex]::Match($ledgerOut, 'VAT_CANDIDATE=(.*)')).Groups[1].Value.Trim()
if (-not $salesCandidate) { $salesCandidate = "Sales" }
if (-not $vatCandidate) { $vatCandidate = "VAT" }

$SalesLedger = $env:SALES_LEDGER
if (-not $SalesLedger) { $SalesLedger = Ask "SALES_LEDGER" "Sales ledger (we found this in Tally - Enter to accept)" $salesCandidate }
$VatLedger = $env:VAT_LEDGER
if (-not $VatLedger) { $VatLedger = Ask "VAT_LEDGER" "VAT ledger (we found this in Tally - Enter to accept)" $vatCandidate }
Write-Host "Sales ledger: $SalesLedger | VAT ledger: $VatLedger"

$Secret = -join ((1..64) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })
$DbPath = ($Root -replace '\\', '/') + "/dev.db"
# Only accept requests addressed to our own tunnel hostname (plus this PC),
# so a self-made tunnel with another hostname is rejected. A customer can
# still edit .env on their own machine, but the app only works through us.
$AllowedHosts = "localhost,127.0.0.1"
if ($TunnelHost) { $AllowedHosts = "$TunnelHost,$AllowedHosts" }
$EnvBody = @"
APP_ENV=production
ALLOWED_HOSTS=$AllowedHosts
DATABASE_URL=sqlite:///$DbPath
SECRET_KEY=$Secret
TALLY_ENABLED=true
TALLY_COMPANY=$Company
TALLY_BASE_URL=$TallyUrl
TALLY_SALES_LEDGER=$SalesLedger
TALLY_VAT_LEDGER=$VatLedger
TALLY_TRN_FIELD=$TrnField
ADMIN_USERNAME=$AdminUser
ADMIN_PASSWORD=$AdminPass
SEED_DEMO=false
"@

Section "4/6" "Saving your settings"
if ($DryRun) {
    Write-Host "[dry-run] would write $Root\.env with:"
    Write-Host ($EnvBody -replace 'SECRET_KEY=.*', 'SECRET_KEY=<generated>' -replace 'ADMIN_PASSWORD=.*', 'ADMIN_PASSWORD=<hidden>')
} else {
    $EnvBody | Set-Content -Encoding ascii (Join-Path $Root ".env")
    try {
        $envPath = Join-Path $Root ".env"
        & icacls $envPath /inheritance:r /grant:r "$($env:USERNAME):F" | Out-Null
    } catch { Write-Host "    Note: restrict .env permissions manually (it contains your secret key)." }
    Ok "Settings saved to .env"
}

if ($DryRun) {
    Write-Host "[dry-run] would create scheduled task AppSalesBackend (AppSalesBackend.exe port 8010)"
} else {
    Section "5/6" "Installing the service (auto-starts on boot)"
    # Stop any backend already running (old install / login auto-start), otherwise
    # the new one can't bind port 8010 and keeps serving stale code.
    try { Stop-ScheduledTask -TaskName "AppSalesBackend" -ErrorAction SilentlyContinue } catch {}
    Get-NetTCPConnection -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 1
    # Hidden launch: a raw task action opens a console window on boot/logon.
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command `"Start-Process -FilePath '$Exe' -ArgumentList 'serve','--host','$BindHost','--port','8010' -WorkingDirectory '$Root' -WindowStyle Hidden`""
    $triggers = @(
        (New-ScheduledTaskTrigger -AtStartup),
        (New-ScheduledTaskTrigger -AtLogOn)
    )
    # Defaults would refuse to start on battery and stop after 3 days.
    $taskSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
    $script:ServiceOk = $false
    try {
        Register-ScheduledTask -TaskName "AppSalesBackend" -Action $action -Trigger $triggers `
            -Settings $taskSettings `
            -Description "AppSales backend (port 8010)" -Force | Out-Null
        # Not started here on purpose: start it from the desktop icon
        # (or it comes up on the next boot/logon).
        $script:ServiceOk = $true
        Write-Host "Service installed - start it with the 'AppSales Backend' desktop icon."
    } catch {
        Write-Host "Could not register scheduled task (run PowerShell as Administrator). Start manually:"
        Write-Host "  & '$Exe' serve --host $BindHost --port 8010"
    }
    Ok "Backend bound to 127.0.0.1 - phones reach it through the Cloudflare tunnel only."
}

# Desktop shortcut: double-click icon starts backend in background
$RunnerBat = Join-Path $Root "run-backend.bat"
@"
@echo off
cd /d "%~dp0"
netstat -ano | findstr ":8010" | findstr LISTENING >nul && exit /b
powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "Start-Process -FilePath '%~dp0backend-exe\AppSalesBackend.exe' -ArgumentList 'serve','--host','$BindHost','--port','8010' -WorkingDirectory '%~dp0' -WindowStyle Hidden"
"@ | Set-Content -Encoding ascii $RunnerBat
# Launchers + uninstaller: a USB install only carries install.ps1, so the
# desktop-icon target and the uninstaller are written here too (overwrite =
# existing installs get upgraded). Same files the GitHub setup zip ships.
if (-not $DryRun) {
    New-Item -ItemType Directory -Force (Join-Path $Root "deploy") | Out-Null
    @'
@echo off
REM Desktop-icon launcher: shows the start/restart/stop menu and
REM keeps the window open afterwards so errors stay readable.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0toggle-backend.ps1"
echo.
echo Launcher finished. If the backend did not start, read backend.log in this folder.
pause
'@ | Set-Content -Encoding ascii (Join-Path $Root "toggle-backend.bat")
    @'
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
'@ | Set-Content -Encoding ascii (Join-Path $Root "toggle-backend.ps1")
    @'
@echo off
REM AppSales backend uninstaller (Windows) -- double-click to run.
REM Elevates to Administrator, runs deploy\uninstall.ps1, keeps window open.
title AppSales Uninstall
echo.
echo   Welcome to AppSales Uninstall.
echo   Windows will ask for permission - click Yes.
echo.
 net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\uninstall.ps1"
echo.
echo Uninstaller finished. Press any key to close...
pause >nul
'@ | Set-Content -Encoding ascii (Join-Path $Root "uninstall.bat")
    @'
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
'@ | Set-Content -Encoding ascii (Join-Path $Root "deploy\uninstall.ps1")
}
if ($DryRun) {
    Write-Host "[dry-run] would create Desktop shortcut 'AppSales Backend' -> run-backend.bat (background)"
} else {
    try {
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut("$env:USERPROFILE\Desktop\AppSales Backend.lnk")
        $shortcut.TargetPath = Join-Path $Root "toggle-backend.bat"
        $shortcut.WorkingDirectory = $Root
        $shortcut.Description = "AppSales Backend: start / restart / stop"
        $shortcut.Save()
        Write-Host "Desktop shortcut created: 'AppSales Backend' - double-click to start, restart, or stop."
        $startupShortcut = $shell.CreateShortcut("$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\AppSales Backend.lnk")
        $startupShortcut.TargetPath = $RunnerBat
        $startupShortcut.WorkingDirectory = $Root
        $startupShortcut.Description = "Start AppSales Backend automatically at login"
        $startupShortcut.Save()
        Write-Host "Auto-start enabled: AppSales Backend will launch at every login."
    } catch {
        Write-Host "Could not create desktop shortcut; use run-backend.bat in the AppSales folder to start in background."
    }
}

$PhoneUrl = "(no tunnel yet - phones cannot connect)"
Section "6/6" "Connecting phones from anywhere (Cloudflare tunnel)"
$setupCf = "y"
if ($setupCf -match '^[yY]') {
    $CfBin = Join-Path $Root "cloudflared-bin\cloudflared.exe"
    if (-not (Test-Path $CfBin)) {
        Step { New-Item -ItemType Directory -Force (Split-Path $CfBin) | Out-Null; Invoke-WebRequest 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile $CfBin } "download cloudflared"
    }
    # Preferred: install with a tunnel TOKEN you created in your own Cloudflare
    # account. Nothing is ever logged into on the customer's PC (no cert.pem
    # with access to your account is left behind).
    $TunnelToken = Ask "TUNNEL_TOKEN" "Tunnel token from your Cloudflare dashboard (press Enter to use your existing login instead)" ""
    if ($TunnelToken) {
        $TunnelHost = Ask "TUNNEL_HOSTNAME" "Phone hostname assigned to that tunnel (e.g. onlinetest.yourdomain.com)" ""
        $existingService = Get-Service -Name "cloudflared" -ErrorAction SilentlyContinue
        if ($DryRun) {
            if ($existingService) {
                Write-Host "[dry-run] cloudflared service exists - would install AppSalesTunnel scheduled task with the token"
            } else {
                Write-Host "[dry-run] would run: $CfBin service install <token>"
            }
        } elseif ($existingService) {
            # Another cloudflared service already exists on this PC (their own
            # tunnel). Don't touch it: run ours as a separate hidden task.
            Write-Host "A cloudflared service already exists - installing the AppSales tunnel separately..."
            Install-TunnelTask $CfBin @("tunnel", "--no-autoupdate", "run", "--token", $TunnelToken) "AppSales Cloudflare tunnel"
        } else {
            Write-Host "Installing the tunnel service..."
            $prevEAP = $ErrorActionPreference; $ErrorActionPreference = "Continue"
            try { & $CfBin service install $TunnelToken } finally { $ErrorActionPreference = $prevEAP }
        }
        if ($TunnelHost) { $PhoneUrl = "https://$TunnelHost" }
    } else {
        $certPath = "$env:USERPROFILE\.cloudflared\cert.pem"
        # The login may live ONLY on the installer USB (APPSALES_CERT_PATH or
        # cert.pem next to this script). It is used in place via --origincert
        # and is never copied onto this machine.
        $usbCert = $null
        if ($env:APPSALES_CERT_PATH -and (Test-Path $env:APPSALES_CERT_PATH)) {
            $usbCert = $env:APPSALES_CERT_PATH
        } elseif ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "cert.pem"))) {
            $usbCert = Join-Path $PSScriptRoot "cert.pem"
        }
        $LoginCert = $null
        if ($usbCert) {
            $LoginCert = $usbCert
            Write-Host "Using the Cloudflare login from the installer USB - it stays on the stick."
        } elseif (Test-Path $certPath) {
            $LoginCert = $certPath
            Write-Host "Using your existing Cloudflare login - no browser needed."
        } else {
            Write-Host "Setting up the secure tunnel - a browser will open for Cloudflare login..."
            if ($DryRun) {
                Write-Host "[dry-run] would run: $CfBin tunnel login"
            } else {
                $prevEAP = $ErrorActionPreference; $ErrorActionPreference = "Continue"
                try { & $CfBin tunnel login } finally { $ErrorActionPreference = $prevEAP }
            }
            if (Test-Path $certPath) { $LoginCert = $certPath }
        }
        $TunnelDomain = Ask "TUNNEL_DOMAIN" "Your domain on Cloudflare (e.g. softtech.me)" "softtech.me"
        $CompanySlug = ($Company.ToLower() -replace '[^a-z0-9]+', '-').Trim('-')
        $TunnelHost = Ask "TUNNEL_HOSTNAME" "Phone hostname (one per company, under your domain)" "$CompanySlug.$TunnelDomain"
        if ($TunnelHost -and $TunnelHost -notmatch '\.') { $TunnelHost = "$TunnelHost.$TunnelDomain" }
        if ($TunnelHost) {
            $TunnelName = ($TunnelHost -split '\.')[0]
            # cloudflared writes routine INFO lines to stderr; with
            # ErrorActionPreference=Stop that kills PowerShell 5.1, so run
            # these with Continue (explicit throws still stop us).
            Step {
                $prevEAP = $ErrorActionPreference
                $ErrorActionPreference = "Continue"
                try {
                    if ($LoginCert) {
                        & $CfBin --origincert $LoginCert tunnel create $TunnelName 2>$null
                        & $CfBin --origincert $LoginCert tunnel route dns --overwrite-dns $TunnelName $TunnelHost 2>$null
                    } else {
                        & $CfBin tunnel create $TunnelName 2>$null
                        & $CfBin tunnel route dns --overwrite-dns $TunnelName $TunnelHost 2>$null
                    }
                } finally { $ErrorActionPreference = $prevEAP }
                Ok "Tunnel created: https://$TunnelHost"
            } "cloudflared tunnel create + route dns"
            # Newest credential file = the tunnel we just created (never an
            # arbitrary older one). cloudflared writes it next to the origin
            # cert, so on a USB install it lands on the stick - copy it home.
            $cfHome = Join-Path $env:USERPROFILE ".cloudflared"
            $credDirs = @($cfHome)
            if ($LoginCert) { $credDirs += (Split-Path -Parent $LoginCert) }
            $cred = Get-ChildItem -Path ($credDirs | Select-Object -Unique) -Filter *.json -ErrorAction SilentlyContinue |
                Sort-Object LastWriteTime -Descending | Select-Object -First 1
            if ($cred -and $cred.DirectoryName -ne $cfHome) {
                New-Item -ItemType Directory -Force $cfHome | Out-Null
                Copy-Item $cred.FullName (Join-Path $cfHome $cred.Name) -Force
                $cred = Get-Item (Join-Path $cfHome $cred.Name)
            }
            if ($DryRun) {
                Write-Host "[dry-run] would write tunnel config for $TunnelHost -> http://localhost:8010 and install the service"
            } elseif ($cred) {
                $uuid = [System.IO.Path]::GetFileNameWithoutExtension($cred.Name)
                $cfg = @"
tunnel: $uuid
credentials-file: $env:USERPROFILE\.cloudflared\$uuid.json
ingress:
  - hostname: $TunnelHost
    service: http://localhost:8010
  - service: http_status:404
"@
                $cfgPath = "$env:USERPROFILE\.cloudflared\config-$TunnelName.yml"
                $cfg | Set-Content -Encoding ascii $cfgPath
                # Verify DNS really points at THIS tunnel: routing by name has
                # been seen landing on a different tunnel (phones then get a
                # 404). Route-by-UUID is idempotent, and its output names the
                # tunnelID it configured - check for ours. (A proxied CNAME
                # never reveals its target via a DNS lookup, so don't check
                # that way.) Also confirm the record resolves at 1.1.1.1 - the
                # local router may have cached NXDOMAIN from before the record
                # existed, which is NOT a routing problem.
                $prevEAP2 = $ErrorActionPreference; $ErrorActionPreference = "Continue"
                try {
                    if ($LoginCert) { $routeOut = (& $CfBin --origincert $LoginCert tunnel route dns --overwrite-dns $uuid $TunnelHost 2>&1 | Out-String) }
                    else { $routeOut = (& $CfBin tunnel route dns --overwrite-dns $uuid $TunnelHost 2>&1 | Out-String) }
                } finally { $ErrorActionPreference = $prevEAP2 }
                $dnsPublic = $false
                try { $dnsPublic = [bool](Resolve-DnsName $TunnelHost -Server 1.1.1.1 -DnsOnly -ErrorAction Stop) } catch {}
                if ($routeOut -match [regex]::Escape("tunnelID=$uuid")) {
                    if ($dnsPublic) {
                        Ok "DNS verified: $TunnelHost -> this tunnel"
                    } else {
                        Ok "DNS routed to this tunnel (if phones say 'address not found', their router cached it before the record existed - wait a few minutes or restart the router)"
                    }
                } else {
                    Write-Host "WARNING: could not confirm $TunnelHost routes to this tunnel."
                    Write-Host "Phones may show a 404 - re-running the installer usually fixes it."
                }
                # cloudflared dropped this tunnel's key next to cert.pem (on the
                # USB). The PC has its own copy in ~/.cloudflared now, so delete
                # the stick copies - a customer's tunnel key must not travel
                # around on the stick. (Never touches the PC's own ~/.cloudflared.)
                if ($LoginCert) {
                    $certDir = Split-Path -Parent $LoginCert
                    if ($certDir -ne $cfHome) {
                        $stickKeys = Get-ChildItem -Path $certDir -Filter *.json -ErrorAction SilentlyContinue |
                            Where-Object { $_.BaseName -match '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' }
                        foreach ($k in $stickKeys) { Remove-Item $k.FullName -Force -ErrorAction SilentlyContinue }
                        if ($stickKeys) { Ok "Tunnel key removed from the USB stick (kept only on this PC)." }
                    }
                }
                $existingCfService = Get-Service -Name "cloudflared" -ErrorAction SilentlyContinue
                if ($existingCfService) {
                    # Their PC already has a cloudflared service (their own or an
                    # older AppSales one) - don't touch it, run ours hidden instead.
                    Install-TunnelTask $CfBin @("--config", $cfgPath, "tunnel", "run", $uuid) "AppSales Cloudflare tunnel ($TunnelHost)"
                } else {
                    $prevEAP = $ErrorActionPreference; $ErrorActionPreference = "Continue"
                    try {
                        & $CfBin --config $cfgPath service install
                    } catch {
                        Install-TunnelTask $CfBin @("--config", $cfgPath, "tunnel", "run", $uuid) "AppSales Cloudflare tunnel ($TunnelHost)"
                    } finally { $ErrorActionPreference = $prevEAP }
                }
            }
            $PhoneUrl = "https://$TunnelHost"
        }
    }
}
# The tunnel hostname is only known now (after the tunnel step), so add it
# to the backend's Host allowlist here.
if (-not $DryRun) {
    $envPath = Join-Path $Root ".env"
    if (Test-Path $envPath) {
        if ($TunnelHost) {
            (Get-Content $envPath) -replace '^ALLOWED_HOSTS=.*$', "ALLOWED_HOSTS=$TunnelHost,localhost,127.0.0.1" | Set-Content -Encoding ascii $envPath
        } else {
            (Get-Content $envPath) -replace '^ALLOWED_HOSTS=.*$', 'ALLOWED_HOSTS=' | Set-Content -Encoding ascii $envPath
        }
    }
}

Write-Host ""
Write-Host "  ==========================================================="
if ($script:ServiceOk) {
    Write-Host "   DONE - AppSales is installed."
} else {
    Write-Host "   DONE - start the backend with the 'AppSales Backend'"
    Write-Host "          desktop icon (or run it as Administrator)."
}
Write-Host "   Phone app - Server URL:  $PhoneUrl"
Write-Host "   Sign in as:              $AdminUser"
Write-Host "  ==========================================================="
Write-Host ""
