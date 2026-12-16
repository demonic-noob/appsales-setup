#!/usr/bin/env bash
# AppSales backend installer (Linux).
# Asks for company details + optional TDL add-on file, auto-detects the
# TRN field and sales/VAT ledgers from Tally, writes .env, and installs
# the backend as a systemd service on port 8010.
#
# Usage:  ./deploy/install.sh [--dry-run]
# Preset answers via env: APP_COMPANY TALLY_BASE_URL ADMIN_USERNAME
#                         ADMIN_PASSWORD TDL_PATH SALES_LEDGER VAT_LEDGER
set -euo pipefail

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

run() {
  if [ "$DRY_RUN" = "1" ]; then echo "[dry-run] $*"; else "$@"; fi
}

ask() {
  # ask VAR "Prompt" "default"  (FORCE_ASK=1 re-prompts with current value)
  local var="$1" prompt="$2" def="${3:-}" val=""
  if [ "${FORCE_ASK:-0}" = "1" ]; then
    def="${!var:-$def}"
    if [ "$DRY_RUN" = "1" ]; then
      val="$def"
    else
      if [ "$var" = "ADMIN_PASSWORD" ]; then
        read -rs -p "$prompt: " val || true; echo
      else
        read -r -p "$prompt [$def]: " val || true
      fi
      val="${val:-$def}"
    fi
  elif [ -n "${!var:-}" ]; then
    val="${!var}"
  elif [ "$DRY_RUN" = "1" ]; then
    val="$def"
  else
    if [ "$var" = "ADMIN_PASSWORD" ]; then
      read -rs -p "$prompt: " val || true; echo
    else
      read -r -p "$prompt [$def]: " val || true
    fi
    val="${val:-$def}"
  fi
  printf -v "$var" '%s' "$val"
}

echo
 echo "  AppSales Setup"
 echo "  ----------------"
 echo "  We will set everything up for you. Just answer a few questions."
 echo
while true; do
  ask APP_COMPANY "Your company name, exactly as it appears in Tally" "${APP_COMPANY:-}"
  ask TALLY_BASE_URL "Is Tally on this same computer? Press Enter for YES, or type its address like http://192.168.1.10:9000" "${TALLY_BASE_URL:-http://localhost:9000}"
  ask ADMIN_USERNAME "Choose an admin username" "${ADMIN_USERNAME:-admin}"
  ask ADMIN_PASSWORD "Choose an admin password (at least 12 characters)" "${ADMIN_PASSWORD:-}"
  ask TDL_PATH "Optional: path to your TRN/TDL file if you have one (press Enter to skip)" "${TDL_PATH:-}"

  if [ -z "$APP_COMPANY" ]; then echo "Company name is required — please type it again."; FORCE_ASK=1; continue; fi
  if [ -z "$ADMIN_PASSWORD" ] || [ "${#ADMIN_PASSWORD}" -lt 8 ]; then
    echo "Admin password must be at least 12 characters — please try again."
    FORCE_ASK=1; continue
  fi

  echo
  echo "Please double-check:"
  echo "  Company:  $APP_COMPANY"
  echo "  Tally at: $TALLY_BASE_URL"
  echo "  Admin:    $ADMIN_USERNAME"
  echo "  TDL file: ${TDL_PATH:-'(none — standard fields will be auto-detected)'}"
  echo
  if [ "$DRY_RUN" = "1" ]; then break; fi
  read -r -p "Continue with these? (Enter = yes, n = go back and change) " CONFIRM || true
  case "${CONFIRM:-y}" in
    n|N) FORCE_ASK=1; echo "Okay — answer again (press Enter to keep the current value shown)." ;;
    *) break ;;
  esac
done
export FORCE_ASK=0
ask ALLOW_LAN "Also allow phones on THIS Wi-Fi network (LAN) to connect directly? [y/N]" "${ALLOW_LAN:-n}"
BIND_HOST="127.0.0.1"
[ "$ALLOW_LAN" = "y" ] || [ "$ALLOW_LAN" = "Y" ] && BIND_HOST="0.0.0.0"

export TALLY_COMPANY="$APP_COMPANY"
export TALLY_BASE_URL

echo "[1/5] Preparing the computer..."
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 not found — installing..."
  if command -v apt-get >/dev/null 2>&1; then
    run sudo apt-get update
    run sudo apt-get install -y python3 python3-venv python3-pip
  elif command -v dnf >/dev/null 2>&1; then
    run sudo dnf install -y python3 python3-pip
  elif command -v apk >/dev/null 2>&1; then
    run sudo apk add python3 py3-pip
  else
    echo "Could not auto-install Python. Install it manually from https://www.python.org/downloads/ then re-run."
    exit 1
  fi
fi
if ! python3 -c "import venv" 2>/dev/null; then
  if command -v apt-get >/dev/null 2>&1; then
    run sudo apt-get install -y python3-venv
  elif command -v dnf >/dev/null 2>&1; then
    run sudo dnf install -y python3
  fi
fi
if [ ! -d .venv ]; then
  run python3 -m venv .venv
fi
run .venv/bin/pip install -q --disable-pip-version-check -r backend/requirements.txt
PYBIN="python3"
[ -x .venv/bin/python ] && PYBIN=".venv/bin/python"

echo "[2/5] Checking your Tally setup..."
TRN_FIELD="VATTINNUMBER"
DETECT_OUT=""
if [ -n "${TDL_PATH:-}" ]; then
  DETECT_OUT=$($PYBIN tools/detect_trn_field.py "$TDL_PATH" 2>/dev/null || true)
else
  DETECT_OUT=$($PYBIN tools/detect_trn_field.py 2>/dev/null || true)
fi
WINNER=$(echo "$DETECT_OUT" | awk '/^WINNER:/{print $2}')
[ -n "$WINNER" ] && TRN_FIELD="$WINNER"
echo "Tax numbers (TRN) will sync automatically."

echo "[3/5] Finding your sales and VAT ledgers in Tally..."
LEDGER_OUT=$($PYBIN - <<'PY'
import sys
sys.path.insert(0, "backend")
try:
    from app.services.tally import TallyClient
    ledgers = TallyClient().get_ledgers()
except Exception:
    ledgers = []
sales = [l.get("NAME") for l in ledgers if "sales account" in str(l.get("PARENT", "")).lower()]
vat = [l.get("NAME") for l in ledgers if "duties" in str(l.get("PARENT", "")).lower() and "vat" in str(l.get("NAME", "")).lower()]
def pick(cands, prefer_out=False):
    if not cands:
        return ""
    if prefer_out:
        for c in cands:
            if "out" in c.lower():
                return c
    return cands[0]
print("SALES_CANDIDATE=" + pick(sales))
print("VAT_CANDIDATE=" + pick(vat, prefer_out=True))
PY
)
SALES_CANDIDATE=$(printf '%s\n' "$LEDGER_OUT" | sed -n 's/^SALES_CANDIDATE=//p' | head -1)
VAT_CANDIDATE=$(printf '%s\n' "$LEDGER_OUT" | sed -n 's/^VAT_CANDIDATE=//p' | head -1)
SALES_LEDGER="${SALES_LEDGER:-${SALES_CANDIDATE:-Sales}}"
VAT_LEDGER="${VAT_LEDGER:-${VAT_CANDIDATE:-VAT}}"
ask SALES_LEDGER "Sales ledger (we found this in Tally — Enter to accept)" "$SALES_LEDGER"
ask VAT_LEDGER "VAT ledger (we found this in Tally — Enter to accept)" "$VAT_LEDGER"
echo "Sales ledger: $SALES_LEDGER | VAT ledger: $VAT_LEDGER"

SECRET_KEY=$($PYBIN -c "import secrets; print(secrets.token_hex(32))") || { echo "Could not generate SECRET_KEY — aborting."; exit 1; }
HOST_IP=$(hostname -I 2>/dev/null | awk '{print $1}' || echo "YOUR-PC-IP")

case "$APP_COMPANY$TALLY_BASE_URL$SALES_LEDGER$VAT_LEDGER$TRN_FIELD" in
  *$'\n'*|*$'\r'*) echo "Illegal character in answers — please re-run and avoid line breaks."; exit 1 ;;
esac

echo "[4/5] Saving your settings..."
ENV_BODY=$(cat <<EOF
APP_ENV=production
DATABASE_URL=sqlite:///$ROOT/dev.db
SECRET_KEY=$SECRET_KEY
TALLY_ENABLED=true
TALLY_COMPANY=$APP_COMPANY
TALLY_BASE_URL=$TALLY_BASE_URL
TALLY_POLL_INTERVAL_SECONDS=120
TALLY_SALES_LEDGER=$SALES_LEDGER
TALLY_VAT_LEDGER=$VAT_LEDGER
TALLY_TRN_FIELD=$TRN_FIELD
ADMIN_USERNAME=$ADMIN_USERNAME
ADMIN_PASSWORD=$ADMIN_PASSWORD
SEED_DEMO=false
EOF
)
if [ "$DRY_RUN" = "1" ]; then
  echo "[dry-run] would write $ROOT/.env:"
  echo "$ENV_BODY" | sed 's/SECRET_KEY=.*/SECRET_KEY=<generated>/; s/ADMIN_PASSWORD=.*/ADMIN_PASSWORD=<hidden>/'
else
  printf '%s\n' "$ENV_BODY" > "$ROOT/.env"
  chmod 600 "$ROOT/.env"
fi

if [ "$DRY_RUN" = "1" ]; then
  echo "[dry-run] would install systemd service appsales (uvicorn port 8010)"
else
  echo "[5/5] Starting the service (it will also start automatically on boot)..."
  UNIT=$(cat <<EOF
[Unit]
Description=AppSales Backend
After=network.target

[Service]
Type=simple
WorkingDirectory=$ROOT
ExecStart=$ROOT/.venv/bin/uvicorn app.main:app --app-dir backend --host $BIND_HOST --port 8010
Restart=always
RestartSec=3
EnvironmentFile=$ROOT/.env

[Install]
WantedBy=multi-user.target
EOF
  )
  if sudo -n true 2>/dev/null; then
    echo "$UNIT" | sudo tee /etc/systemd/system/appsales.service >/dev/null
    sudo systemctl daemon-reload
    sudo systemctl enable --now appsales
    if [ "$ALLOW_LAN" = "y" ] || [ "$ALLOW_LAN" = "Y" ]; then sudo ufw allow 8010/tcp 2>/dev/null || true; fi
  else
    echo "$UNIT" | sudo tee /etc/systemd/system/appsales.service >/dev/null || \
      echo "Could not install service (sudo needed). Run manually:"
    echo "  sudo cp the unit above to /etc/systemd/system/appsales.service"
    echo "  sudo systemctl enable --now appsales"
  fi
fi

# Desktop starter: double-click icon runs backend in background
cat > "$ROOT/run-backend.sh" <<EOF
#!/usr/bin/env bash
cd "$(dirname "$0")"
nohup .venv/bin/uvicorn app.main:app --app-dir backend --host $BIND_HOST --port 8010 >/tmp/appsales-backend.log 2>&1 &
echo "AppSales backend starting in background (log: /tmp/appsales-backend.log)"
EOF
chmod +x "$ROOT/run-backend.sh"
if [ -d "$HOME/Desktop" ]; then
  cat > "$HOME/Desktop/AppSales Backend.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=AppSales Backend
Comment=Start, restart or stop the AppSales backend
Exec=$ROOT/toggle-backend.sh
Icon=utilities-terminal
Terminal=true
Categories=Utility;
EOF
  chmod +x "$HOME/Desktop/AppSales Backend.desktop"
  echo "Desktop shortcut created: 'AppSales Backend' (double-click to start, restart, or stop)"
else
  echo "No Desktop folder found — start anytime with ./run-backend.sh"
fi

PHONE_URL="http://$HOST_IP:8010"
[ "$ALLOW_LAN" = "y" ] || [ "$ALLOW_LAN" = "Y" ] || PHONE_URL="(run the Cloudflare step above to connect phones)"
echo
echo "Optional: let phones connect from ANY Wi-Fi or mobile data (free, via Cloudflare)."
ask SETUP_CLOUDFLARE "Set that up now? [Y/n]" "${SETUP_CLOUDFLARE:-y}"
if [ "$SETUP_CLOUDFLARE" = "y" ] || [ "$SETUP_CLOUDFLARE" = "Y" ]; then
  echo "Setting up the secure tunnel — a browser will open for Cloudflare login..."
  CF_BIN="$ROOT/cloudflared-bin/cloudflared"
  if [ ! -x "$CF_BIN" ]; then
    CF_ARCH=$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/')
    run mkdir -p "$ROOT/cloudflared-bin"
    run curl -sSL -o "$CF_BIN" "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$CF_ARCH"
    run chmod +x "$CF_BIN"
  fi
  if [ "$DRY_RUN" = "1" ]; then
    echo "[dry-run] would run: $CF_BIN tunnel login"
  else
    "$CF_BIN" tunnel login || true
  fi
  ask TUNNEL_DOMAIN "Your domain on Cloudflare (e.g. softtech.me)" "${TUNNEL_DOMAIN:-softtech.me}"
  COMPANY_SLUG=$(echo "$APP_COMPANY" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9]\+/-/g; s/^-//; s/-$//')
  ask TUNNEL_HOSTNAME "Phone hostname (one per company, under your domain)" "${TUNNEL_HOSTNAME:-$COMPANY_SLUG.$TUNNEL_DOMAIN}"
  if [ -n "$TUNNEL_HOSTNAME" ]; then
    TUNNEL_NAME="appsales-$(echo "$TUNNEL_HOSTNAME" | cut -d. -f1)"
    run "$CF_BIN" tunnel create "$TUNNEL_NAME" || true
    run "$CF_BIN" tunnel route dns "$TUNNEL_NAME" "$TUNNEL_HOSTNAME" || true
    TUNNEL_UUID=$(ls ~/.cloudflared/*.json 2>/dev/null | head -1 | sed 's/.*\///;s/\.json//')
    if [ "$DRY_RUN" = "1" ]; then
      echo "[dry-run] would write tunnel config for $TUNNEL_HOSTNAME -> http://localhost:8010 and install the service"
    elif [ -n "$TUNNEL_UUID" ]; then
      cat > ~/.cloudflared/config.yml <<EOF
tunnel: $TUNNEL_UUID
credentials-file: $HOME/.cloudflared/$TUNNEL_UUID.json
ingress:
  - hostname: $TUNNEL_HOSTNAME
    service: http://localhost:8010
  - service: http_status:404
EOF
      sudo mkdir -p /etc/cloudflared 2>/dev/null || true
      sudo cp ~/.cloudflared/config.yml /etc/cloudflared/config.yml 2>/dev/null || true
      sudo "$CF_BIN" service install 2>/dev/null || echo "Start it with: $CF_BIN tunnel --config ~/.cloudflared/config.yml run $TUNNEL_NAME"
    fi
    PHONE_URL="https://$TUNNEL_HOSTNAME"
  fi
fi

echo
echo "  ----------------------------------------"
echo "  All done — AppSales is running."
echo "  ----------------------------------------"
echo "  On the phone app, use this Server URL:"
echo "      $PHONE_URL"
echo "  Sign in with username: $ADMIN_USERNAME"
echo "  ----------------------------------------"
