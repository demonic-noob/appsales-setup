#!/usr/bin/env bash
# One-liner AppSales installer (Linux/macOS):
#   curl -fsSL https://raw.githubusercontent.com/demonic-noob/appsales-setup/main/remote-install.sh | bash
# Downloads the setup zip, extracts it, and runs the installer.
# Override source/target with APPSALES_ZIP_URL / APPSALES_HOME.
set -euo pipefail

ZIP_URL="${APPSALES_ZIP_URL:-https://github.com/demonic-noob/appsales-setup/releases/latest/download/AppSales-Setup.zip}"
TARGET="${APPSALES_HOME:-$HOME/AppSales}"

echo "AppSales Setup — downloading installer package..."
mkdir -p "$TARGET"
TMP_ZIP="$(mktemp)"
trap 'rm -f "$TMP_ZIP"' EXIT
curl -fsSL -o "$TMP_ZIP" "$ZIP_URL"
echo "Extracting to $TARGET ..."
python3 -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$TMP_ZIP" "$TARGET"
echo "Starting setup..."
exec bash "$TARGET/deploy/install.sh" "$@"
