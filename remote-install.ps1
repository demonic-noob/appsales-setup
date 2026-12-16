# One-liner AppSales installer (Windows, run in PowerShell):
#   irm https://raw.githubusercontent.com/demonic-noob/appsales-setup/main/remote-install.ps1 | iex
# Downloads the setup zip, extracts it, and runs the installer.
# Override source/target with $env:APPSALES_ZIP_URL / $env:APPSALES_HOME.
$ZipUrl = if ($env:APPSALES_ZIP_URL) { $env:APPSALES_ZIP_URL } else { "https://github.com/demonic-noob/appsales-setup/releases/latest/download/AppSales-Setup.zip" }
$Target = if ($env:APPSALES_HOME) { $env:APPSALES_HOME } else { "C:\AppSales" }
try {
    New-Item -ItemType Directory -Force $Target -ErrorAction Stop | Out-Null
} catch {
    $Target = Join-Path $env:USERPROFILE "AppSales"
    New-Item -ItemType Directory -Force $Target | Out-Null
}
Write-Host "Install location: $Target"

Write-Host "AppSales Setup - downloading installer package..."
New-Item -ItemType Directory -Force $Target | Out-Null
$TmpZip = Join-Path $env:TEMP "appsales-setup.zip"
Invoke-WebRequest $ZipUrl -OutFile $TmpZip
Write-Host "Extracting to $Target ..."
Expand-Archive -Path $TmpZip -DestinationPath $Target -Force
Write-Host "Starting setup..."
& (Join-Path $Target "deploy\install.ps1")
