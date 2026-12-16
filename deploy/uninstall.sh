#!/usr/bin/env bash
# AppSales backend uninstaller (Linux).
# Stops/removes the systemd service and tunnel service, desktop entries.
# Asks before deleting data (database/.env) or the whole install folder.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo
echo "  AppSales Uninstall"
echo "  ------------------"
echo "  This stops the backend and removes its services and shortcuts."
echo

# Stop anything listening on 8010
listening_on_8010() { ss -tlnp 2>/dev/null | grep ':8010 ' | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | head -1; }
PID_NOW=$(listening_on_8010 || true)
if [ -n "${PID_NOW:-}" ]; then
  kill "$PID_NOW" 2>/dev/null || true
  echo "Stopped backend process."
fi

if command -v systemctl >/dev/null 2>&1; then
  sudo systemctl stop appsales 2>/dev/null || true
  sudo systemctl disable appsales 2>/dev/null || true
  sudo rm -f /etc/systemd/system/appsales.service
  sudo systemctl stop cloudflared 2>/dev/null || true
  sudo systemctl disable cloudflared 2>/dev/null || true
  sudo rm -f /etc/systemd/system/cloudflared.service /etc/cloudflared/config.yml
  sudo systemctl daemon-reload 2>/dev/null || true
  echo "Removed services."
fi

rm -f "$HOME/Desktop/AppSales Backend.desktop"
echo "Removed desktop shortcut."

read -r -p "Also delete all AppSales data (database, .env, logs)? [y/N] " ANSWER || true
if [ "${ANSWER:-}" = "y" ] || [ "${ANSWER:-}" = "Y" ]; then
  rm -f "$ROOT/dev.db" "$ROOT/dev.db-wal" "$ROOT/dev.db-shm" "$ROOT/.env" \
        "$ROOT/backend.log" "$ROOT/backend.err.log" /tmp/appsales-backend.log
  echo "Data deleted."
  read -r -p "Also delete the whole AppSales folder ($ROOT)? [y/N] " FOLDER_ANSWER || true
  if [ "${FOLDER_ANSWER:-}" = "y" ] || [ "${FOLDER_ANSWER:-}" = "Y" ]; then
    ( cd /tmp && rm -rf "$ROOT" ) && echo "Folder deleted: $ROOT"
  fi
else
  echo "Data kept (dev.db / .env untouched). Delete them manually anytime to reset."
fi

echo
echo "Uninstall complete. The backend will not start on boot anymore."
