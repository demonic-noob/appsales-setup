#!/usr/bin/env bash
# One-liner AppSales installer (Linux/macOS):
#   curl -fsSL https://raw.githubusercontent.com/demonic-noob/appsales-setup/main/remote-install.sh | bash
# Downloads the setup zip, verifies its checksum (when SHA256SUMS is
# published next to it), safely extracts it, and runs the installer.
# Override source/target with APPSALES_ZIP_URL / APPSALES_HOME.
set -euo pipefail

ZIP_URL="${APPSALES_ZIP_URL:-https://github.com/demonic-noob/appsales-setup/releases/latest/download/AppSales-Setup.zip}"
if [ -n "${APPSALES_HOME:-}" ]; then
  TARGET="$APPSALES_HOME"
elif sudo -n mkdir -p /opt/AppSales 2>/dev/null; then
  sudo chown "$USER" /opt/AppSales 2>/dev/null || true
  TARGET="/opt/AppSales"
else
  TARGET="$HOME/AppSales"
fi
echo "Install location: $TARGET"

echo "AppSales Setup — downloading installer package..."
mkdir -p "$TARGET"
TMP_ZIP="$(mktemp)"
trap 'rm -f "$TMP_ZIP"' EXIT
curl -fsSL -o "$TMP_ZIP" "$ZIP_URL"

# Verify checksum when the publisher provides SHA256SUMS next to the zip.
SUMS_URL="${ZIP_URL%/*}/SHA256SUMS"
if curl -fsSL -o "$TMP_ZIP.sha256" "$SUMS_URL" 2>/dev/null; then
  EXPECTED=$(awk '/AppSales-Setup\.zip/{print $1; exit}' "$TMP_ZIP.sha256" || true)
  if [ -n "$EXPECTED" ]; then
    ACTUAL=$(sha256sum "$TMP_ZIP" | awk '{print $1}')
    if [ "$ACTUAL" != "$EXPECTED" ]; then
      echo "Checksum mismatch — refusing to install." >&2
      exit 1
    fi
    echo "Checksum verified."
  fi
  rm -f "$TMP_ZIP.sha256"
else
  echo "Warning: no SHA256SUMS published — skipping checksum verification." >&2
fi

echo "Extracting to $TARGET ..."
python3 - "$TMP_ZIP" "$TARGET" <<'PY'
import os, sys, zipfile
src, dest = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(dest, exist_ok=True)
with zipfile.ZipFile(src) as zf:
    for member in zf.infolist():
        target = os.path.abspath(os.path.join(dest, member.filename))
        if os.path.commonpath([dest, target]) != dest:
            raise SystemExit(f"unsafe zip entry: {member.filename!r}")
        zf.extract(member, dest)
PY
echo "Starting setup..."
exec bash "$TARGET/deploy/install.sh" "$@"
