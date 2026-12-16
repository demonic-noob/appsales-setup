#!/usr/bin/env bash
# One-command AppSales backend uninstall (Linux): ./uninstall.sh
exec bash "$(dirname "$0")/deploy/uninstall.sh" "$@"
