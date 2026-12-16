#!/usr/bin/env bash
cd "deploy"
nohup .venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8010 >/tmp/appsales-backend.log 2>&1 &
echo "AppSales backend starting in background (log: /tmp/appsales-backend.log)"
