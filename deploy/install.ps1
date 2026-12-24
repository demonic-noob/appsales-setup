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
Write-Host "  AppSales Setup"
Write-Host "  ----------------"
Write-Host "  We will set everything up for you. Just answer a few questions."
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
$AllowLan = Ask "ALLOW_LAN" "Also allow phones on THIS Wi-Fi network (LAN) to connect directly? [y/N]" "n"
$BindHost = if ($AllowLan -match '^[yY]') { "0.0.0.0" } else { "127.0.0.1" }
$env:TALLY_COMPANY = $Company
$env:TALLY_BASE_URL = $TallyUrl

Write-Host "[1/5] Preparing the computer..."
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
    }
}

Write-Host "[2/5] Checking your Tally setup..."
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

Write-Host "[3/5] Finding your sales and VAT ledgers in Tally..."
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
if ($AllowLan -match '^[yY]') {
    $lanIp = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -match '^(192\.168|10\.|172\.)' } |
        Select-Object -First 1).IPAddress
    if ($lanIp) { $AllowedHosts = "$AllowedHosts,$lanIp" }
}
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

Write-Host "[4/5] Saving your settings..."
if ($DryRun) {
    Write-Host "[dry-run] would write $Root\.env with:"
    Write-Host ($EnvBody -replace 'SECRET_KEY=.*', 'SECRET_KEY=<generated>' -replace 'ADMIN_PASSWORD=.*', 'ADMIN_PASSWORD=<hidden>')
} else {
    $EnvBody | Set-Content -Encoding ascii (Join-Path $Root ".env")
    try {
        $envPath = Join-Path $Root ".env"
        & icacls $envPath /inheritance:r /grant:r "$($env:USERNAME):F" | Out-Null
    } catch { Write-Host "Note: restrict .env permissions manually (it contains your secret key)." }
}

if ($DryRun) {
    Write-Host "[dry-run] would create scheduled task AppSalesBackend (AppSalesBackend.exe port 8010)"
} else {
    Write-Host "[5/5] Starting the service (it will also start automatically on boot)..."
    # Stop any backend already running (old install / login auto-start), otherwise
    # the new one can't bind port 8010 and keeps serving stale code.
    try { Stop-ScheduledTask -TaskName "AppSalesBackend" -ErrorAction SilentlyContinue } catch {}
    Get-NetTCPConnection -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 1
    $action = New-ScheduledTaskAction -Execute $Exe `
        -Argument "serve --host $BindHost --port 8010" `
        -WorkingDirectory $Root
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
    if ($AllowLan -match '^[yY]') {
        try {
            New-NetFirewallRule -DisplayName "AppSales API (8010)" -Direction Inbound -LocalPort 8010 -Protocol TCP -Action Allow -ErrorAction Stop | Out-Null
            Write-Host "Firewall: port 8010 opened for phones on this network."
        } catch {
            Write-Host "Firewall: allow inbound TCP 8010 manually if phones cannot connect:"
            Write-Host "  New-NetFirewallRule -DisplayName 'AppSales API (8010)' -Direction Inbound -LocalPort 8010 -Protocol TCP -Action Allow"
        }
    } else {
        Write-Host "LAN access disabled by design - phones connect via the Cloudflare tunnel."
    }
}

# Desktop shortcut: double-click icon starts backend in background
$RunnerBat = Join-Path $Root "run-backend.bat"
@"
@echo off
cd /d "%~dp0"
netstat -ano | findstr ":8010" | findstr LISTENING >nul && exit /b
start "AppSales Backend" /min "%~dp0backend-exe\AppSalesBackend.exe" serve --host $BindHost --port 8010
"@ | Set-Content -Encoding ascii $RunnerBat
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

$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -like "192.168.*" } | Select-Object -First 1).IPAddress
if (-not $ip) { $ip = "YOUR-PC-IP" }
$PhoneUrl = if ($AllowLan -match '^[yY]') { "http://$ip`:8010" } else { "(run the Cloudflare step above to connect phones)" }
Write-Host ""
Write-Host "Optional: let phones connect from ANY Wi-Fi or mobile data (free, via Cloudflare)."
# The tunnel is required: the backend stops serving while it is down.
Write-Host ""
Write-Host "Connecting phones from anywhere (Cloudflare tunnel) - required."
$setupCf = "y"
if ($setupCf -match '^[yY]') {
    $CfBin = Join-Path $Root "cloudflared-bin\cloudflared.exe"
    if (-not (Test-Path $CfBin)) {
        Step { New-Item -ItemType Directory -Force (Split-Path $CfBin) | Out-Null; Invoke-WebRequest 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile $CfBin } "download cloudflared"
    }
    # Preferred: install with a tunnel TOKEN you created in your own Cloudflare
    # account. Nothing is ever logged into on the customer's PC (no cert.pem
    # with access to your account is left behind).
    $TunnelToken = Ask "TUNNEL_TOKEN" "Tunnel token from your Cloudflare dashboard (recommended - press Enter to log in instead)" ""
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
            # tunnel). Don't touch it: run ours as a separate scheduled task.
            Write-Host "A cloudflared service already exists - installing the AppSales tunnel separately..."
            $taskAction = New-ScheduledTaskAction -Execute $CfBin `
                -Argument "tunnel --no-autoupdate run --token $TunnelToken"
            $taskTrigger = New-ScheduledTaskTrigger -AtStartup
            Register-ScheduledTask -TaskName "AppSalesTunnel" -Action $taskAction `
                -Trigger $taskTrigger -Description "AppSales Cloudflare tunnel" -Force | Out-Null
            Start-ScheduledTask -TaskName "AppSalesTunnel"
            Write-Host "AppSales tunnel installed as scheduled task 'AppSalesTunnel'."
        } else {
            Write-Host "Installing the tunnel service..."
            & $CfBin service install $TunnelToken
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
                & $CfBin tunnel login
            }
            if (Test-Path $certPath) { $LoginCert = $certPath }
        }
        $TunnelDomain = Ask "TUNNEL_DOMAIN" "Your domain on Cloudflare (e.g. softtech.me)" "softtech.me"
        $CompanySlug = ($Company.ToLower() -replace '[^a-z0-9]+', '-').Trim('-')
        $TunnelHost = Ask "TUNNEL_HOSTNAME" "Phone hostname (one per company, under your domain)" "$CompanySlug.$TunnelDomain"
        if ($TunnelHost) {
            $TunnelName = "appsales-" + ($TunnelHost -split '\.')[0]
            Step {
                if ($LoginCert) {
                    & $CfBin --origincert $LoginCert tunnel create $TunnelName 2>$null
                    & $CfBin --origincert $LoginCert tunnel route dns --overwrite-dns $TunnelName $TunnelHost 2>$null
                } else {
                    & $CfBin tunnel create $TunnelName 2>$null
                    & $CfBin tunnel route dns --overwrite-dns $TunnelName $TunnelHost 2>$null
                }
                Write-Host 'Tunnel created.'
            } "cloudflared tunnel create + route dns"
            # Newest credential file = the tunnel we just created (never an arbitrary older one).
            $cred = Get-ChildItem "$env:USERPROFILE\.cloudflared\*.json" -ErrorAction SilentlyContinue |
                Sort-Object LastWriteTime -Descending | Select-Object -First 1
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
                try { & $CfBin --config $cfgPath service install } catch { Write-Host "Start it with: & '$CfBin' --config `"$cfgPath`" run $TunnelName" }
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
Write-Host "  ----------------------------------------"
if ($script:ServiceOk) {
    Write-Host "  All done - AppSales is installed."
} else {
    Write-Host "  Install done - start the backend with the desktop icon"
    Write-Host "  ('AppSales Backend'), or from PowerShell as Administrator."
}
Write-Host "  ----------------------------------------"
Write-Host "  On the phone app, use this Server URL:"
Write-Host "      $PhoneUrl"
Write-Host "  Sign in with username: $AdminUser"
Write-Host "  ----------------------------------------"
