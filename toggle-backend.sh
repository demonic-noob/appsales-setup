#!/usr/bin/env bash
# AppSales Backend toggle (desktop icon target).
# - Not running  -> Enter to start in background
# - Running      -> [R]estart / [S]top / [Enter] leave running
cd "$(dirname "$0")"
PORT=8010

backend_pid() {
  ss -tlnp 2>/dev/null | grep ":$PORT " | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | head -1
}

start_backend() {
  nohup .venv/bin/uvicorn app.main:app --app-dir backend \
    --host 127.0.0.1 --port $PORT >/tmp/appsales-backend.log 2>&1 &
  sleep 2
  if [ -n "$(backend_pid)" ]; then
    echo "Backend started (port $PORT). Log: /tmp/appsales-backend.log"
  else
    echo "Backend did not start - check /tmp/appsales-backend.log"
  fi
}

PID_NOW=$(backend_pid)
if [ -n "${PID_NOW:-}" ]; then
  echo "AppSales Backend is RUNNING (PID $PID_NOW, port $PORT)."
  read -r -p "[R]estart  [S]top  [Enter] keep running and close: " CHOICE || true
  case "${CHOICE:-}" in
    r|R)
      kill "$PID_NOW" 2>/dev/null; sleep 2; start_backend ;;
    s|S)
      kill "$PID_NOW" 2>/dev/null; echo "Backend stopped." ;;
    *) ;;
  esac
else
  echo "AppSales Backend is NOT running."
  read -r -p "[Enter] Start now  [n] close: " CHOICE || true
  case "${CHOICE:-}" in
    n|N) ;;
    *) start_backend ;;
  esac
fi
