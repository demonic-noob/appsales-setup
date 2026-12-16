#!/usr/bin/env bash
# Start the AppSales backend in the background. Log: /tmp/appsales-backend.log
cd "$(dirname "$0")"
nohup .venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8010 >/tmp/appsales-backend.log 2>&1 &
echo "AppSales backend starting in background (log: /tmp/appsales-backend.log)"
