# AppSales Setup

<p align="center">
  <b>The field-sales backend for Tally — installed in minutes, syncs automatically.</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-blue" alt="Platform">
  <img src="https://img.shields.io/badge/Python-3.11%2B-green" alt="Python">
  <img src="https://img.shields.io/badge/Backend-Port%208010-orange" alt="Port 8010">
</p>

AppSales connects your salesmen's phones to **Tally Prime**: customers, items,
stock quantities, sales orders, tax invoices, and receipts — online and offline,
with automatic sync every 2 minutes and a full audit trail.

---

## 🚀 Quick install (recommended)

**Linux / macOS**
```bash
curl -fsSL https://raw.githubusercontent.com/demonic-noob/appsales-setup/main/remote-install.sh | bash
```

**Windows (PowerShell)**
```powershell
irm https://raw.githubusercontent.com/demonic-noob/appsales-setup/main/remote-install.ps1 | iex
```

**Offline:** download `AppSales-Setup.zip` from [Releases](../../releases),
extract it, and double-click **`START-HERE.bat`** (Windows) or run `./install.sh` (Linux).

The installer downloads everything it needs, asks a few questions, detects your
sales/VAT ledgers and TRN field from Tally automatically, and installs the
backend as an auto-starting service.

## ❓ What it asks

| Question | What to answer |
|---|---|
| Company name | Exactly as loaded in Tally (e.g. `Onlinetest`) |
| Tally on this PC? | Press Enter for yes (`localhost:9000`), or type its address (e.g. `http://192.168.1.50:9000`) |
| Admin username / password | Your login for the app (password: min. 8 characters) |
| TDL file (optional) | Path to your TRN add-on `.txt` if you have one; blank to skip — TRN detection falls back to standard fields |

You review everything before anything installs — press `n` to go back and change answers.

## ✅ After installation

- **Phone app login:** Server URL printed at the end of install, username = the admin you created.
- **Desktop icon:** *AppSales Backend* — double-click to start / restart / stop.
- **Auto-start:** the backend starts automatically when the PC boots.
- **On phones:** the first time an *admin* signs in, a short setup screen collects company details (address, TRN, bank details) used on printed invoices/receipts.

## 🌍 Access from any Wi-Fi (Cloudflare Tunnel, free)

The installer can set this up for you at the end (default **Yes**):

1. `cloudflared tunnel login` — browser opens; sign in / select your domain.
2. One hostname per company under your domain, e.g. `onlinetest.softtech.me` → tunnel → this PC's backend.
3. Installed as a service (auto-start). Phones then use `https://<company>.<yourdomain>` from anywhere.

Manual alternative: **LAN-only mode** (opt-in during install) — phones on the same Wi-Fi connect directly to `http://<pc-ip>:8010`.

## 🔄 Updating

Re-run the one-liner (or copy the new zip over the install folder): your `.env`
(company, secrets) and database are preserved; the service restarts with the new code.

## 💾 Backup

| What | Where |
|---|---|
| Database (SQLite) | `dev.db` in the install folder — copy it somewhere safe |
| Configuration + secrets | `.env` in the install folder — **keep private**, contains your signing key |
| PostgreSQL (optional) | `pg_dump` — see `docker-compose` notes in the backend folder |

## 🛠 Troubleshooting

| Symptom | Fix |
|---|---|
| Phone can't connect on Wi-Fi | Same Wi-Fi as the PC? Firewall: allow inbound TCP **8010** (`New-NetFirewallRule` on Windows / `ufw allow 8010/tcp` on Linux) |
| Backend won't start | Check `backend.log` in the install folder; common cause: fresh folder without installer-generated `.env` |
| “Tally Offline” in app | Tally must be open with the company loaded and its HTTP server on port 9000 (F1 → Configure → Advanced Configuration). Status refreshes every ~2 min |
| Tally shows Memory Access Violation | Close Tally fully, reopen, load the company. If it persists: stop Print Spooler to test, then `F1 → Troubleshooting → Repair` (backup first) |
| TRN missing for customers | Run `tools/detect_trn_field.py [your-tdl-file]` to find the right field, set `TALLY_TRN_FIELD` in `.env`, restart — or import via `tools/import_trn.py`, or type it in the app's customer screen |

## 📁 What's in this repo

```
START-HERE.bat / install.sh     ← start here
remote-install.sh / .ps1        ← one-liner entry points
deploy/                         ← installers (Windows + Linux)
backend/                        ← the API + Tally bridge (port 8010)
tools/                          ← TRN field detector + TRN importer
run-backend.*                   ← background start helpers
toggle-backend.*                ← desktop-icon start/stop/restart toggle
```

---

*AppSales — offline-first field sales for Tally Prime.*
