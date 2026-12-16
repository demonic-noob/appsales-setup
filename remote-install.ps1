# One-liner AppSales installer (Windows, run in PowerShell):
#   irm https://raw.githubusercontent.com/demonic-noob/appsales-setup/main/remote-install.ps1 | iex
# Downloads the setup zip, verifies its checksum (when SHA256SUMS is
# published next to it), extracts it, and runs the installer.
# Override source/target with $env:APPSALES_ZIP_URL / $env:APPSALES_HOME.
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force -ErrorAction SilentlyContinue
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
$TmpZip = Join-Path $env:TEMP "appsales-setup.zip"
Invoke-WebRequest $ZipUrl -OutFile $TmpZip

# Verify checksum when the publisher provides SHA256SUMS next to the zip.
$SumUrl = $ZipUrl.Substring(0, $ZipUrl.LastIndexOf('/') + 1) + "SHA256SUMS"
try {
    $sums = (Invoke-WebRequest $SumUrl -UseBasicParsing).Content
    $line = ($sums -split "`n" | Where-Object { $_ -match 'AppSales-Setup\.zip' } | Select-Object -First 1)
    if ($line) {
        $expected = ($line -split '\s+')[0].Trim().ToLower()
        $actual = (Get-FileHash $TmpZip -Algorithm SHA256).Hash.ToLower()
        if ($actual -ne $expected) { throw "Checksum mismatch - refusing to install." }
        Write-Host "Checksum verified."
    }
} catch {
    if ($_.Exception.Message -match 'Checksum mismatch') { throw }
    Write-Host "Warning: no SHA256SUMS published - skipping checksum verification."
}

Write-Host "Extracting to $Target ..."
# Reject zip-slip entries before expanding.
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead($TmpZip)
try {
    foreach ($entry in $zip.Entries) {
        $dest = [System.IO.Path]::GetFullPath((Join-Path $Target $entry.FullName))
        if (-not $dest.StartsWith($Target)) { throw "Unsafe zip entry: $($entry.FullName)" }
    }
} finally { $zip.Dispose() }
Expand-Archive -Path $TmpZip -DestinationPath $Target -Force
Write-Host "Starting setup..."
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Target "deploy\install.ps1")
