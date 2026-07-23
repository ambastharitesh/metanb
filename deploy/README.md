# Deploying Metaproject to EC2

Single-origin setup: **nginx** serves the built React app and reverse-proxies
`/api` to a **uvicorn** service (systemd). RDS is reached in-VPC (no VPN), and
Voyage/Qdrant over outbound HTTPS.

```
Browser ──▶ nginx :80  ──┬── /       → frontend/dist (static)
   (EC2 public IP)       └── /api/…  → 127.0.0.1:8000 (uvicorn, SSE)
uvicorn ──▶ RDS (in-VPC)  +  Voyage / Qdrant (outbound HTTPS)
```

Files in this folder:
- `metaproject-api.service` — systemd unit for the API
- `nginx-metaproject.conf` — nginx site config (static + `/api` + SSE)
- `deploy.sh` — repeatable deploy from your Mac (run after first-time setup)

Placeholders below assume `ubuntu@32.184.8.193`, key `clair-meta-key.pem`, and
code at `/home/ubuntu/metaproject`. Adjust if yours differ.

---

## 0. Prerequisites (one-time, in AWS console)

1. **EC2 security group** inbound: allow `22` (SSH, your IP) and `80` (HTTP,
   `0.0.0.0/0` or your IP). Add `443` later if you attach a domain + TLS.
2. **RDS security group**: confirm it allows inbound `3306` from the EC2
   instance/SG (it already works from the box, so this is likely set).
3. Confirm outbound HTTPS from EC2 is open (default) — needed for Voyage & Qdrant.

---

## 1. First-time server bootstrap (run ON the box)

```bash
ssh -i clair-meta-key.pem ubuntu@32.184.8.193

sudo apt update
sudo apt install -y python3-venv nginx rsync
mkdir -p ~/metaproject
```

Leave this SSH session open for step 4.

---

## 2. Push the code (run on your MAC, from repo root)

The build tool needs Node locally (you already have it). This copies backend
code + a locally built frontend bundle. It does **not** copy `.env`.

```bash
cd frontend && npm ci && npm run build && cd ..     # produces frontend/dist

rsync -avz -e "ssh -i clair-meta-key.pem" \
  --exclude '.venv' --exclude 'node_modules' --exclude '.git' \
  --exclude '.env' --exclude '__pycache__' \
  backend frontend/dist frontend/index.html \
  ubuntu@32.184.8.193:/home/ubuntu/metaproject/
```

> After this first push, day-to-day deploys are just `./deploy/deploy.sh`.

---

## 3. Copy the secrets file (run on your MAC)

`.env` is gitignored and never rsynced, so copy it explicitly (once, and again
whenever it changes):

```bash
scp -i clair-meta-key.pem backend/.env \
  ubuntu@32.184.8.193:/home/ubuntu/metaproject/backend/.env
```

Then on the box, set the production CORS origin (edit `backend/.env`):

```
CORS_ORIGINS=http://32.184.8.193
```

(Same-origin means CORS barely matters, but keep it correct.)

---

## 4. Python venv + deps (run ON the box)

```bash
cd ~/metaproject/backend
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

# Smoke test: should print JSON name/version then exit.
.venv/bin/python -c "from app.main import app; print('import OK')"
```

---

## 5. Install the API as a systemd service (run ON the box)

```bash
sudo cp ~/metaproject/deploy/metaproject-api.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now metaproject-api

sudo systemctl status metaproject-api --no-pager
curl -s http://127.0.0.1:8000/          # -> {"name":"Metaproject...","version":"..."}
```

Logs: `journalctl -u metaproject-api -f`

---

## 6. Install nginx site (run ON the box)

```bash
sudo cp ~/metaproject/deploy/nginx-metaproject.conf /etc/nginx/sites-available/metaproject
sudo ln -sf /etc/nginx/sites-available/metaproject /etc/nginx/sites-enabled/metaproject
sudo rm -f /etc/nginx/sites-enabled/default      # drop the default welcome page

# nginx runs as www-data and must be able to TRAVERSE into the home dir to reach
# frontend/dist. Ubuntu creates /home/ubuntu as 0750, which blocks it (500 +
# "stat() ... Permission denied" in the error log). Grant traverse-only (not list):
chmod o+x /home/ubuntu
chmod -R o+rX ~/metaproject/frontend/dist

sudo nginx -t                                    # config test
sudo systemctl reload nginx
```

Now open **http://32.184.8.193/** in a browser. Register/log in, run a
quantitative chat, and a qualitative one to confirm SSE streaming + sources.

---

## 7. Move the embedding backfill onto the box (the big win)

In-VPC = no VPN blips = no more lock-timeout crashes. The job is resumable via
the `app_embed_status` table, so it just picks up where the local run left off.

```bash
ssh -i clair-meta-key.pem ubuntu@32.184.8.193
cd ~/metaproject/backend

# Run detached so it survives logout; logs to a file.
nohup .venv/bin/python -u -m scripts.embed_transcripts --year 2026 \
  > ~/embed_2026.log 2>&1 &

# Watch it:
tail -f ~/embed_2026.log
```

Check progress anytime:

```bash
.venv/bin/python - <<'PY'
from sqlalchemy import text
from app.core.database import app_engine
with app_engine.connect() as c:
    print("checkpointed videos:", c.execute(text("SELECT COUNT(*) FROM app_embed_status")).scalar())
PY
```

**Hand-off from the local run:** let the Mac run keep going until the box is
serving traffic, then stop the local job (Ctrl-C / kill) and start the one on
EC2. No data is lost or duplicated — both write the same checkpoints.

---

## 8. Day-to-day redeploys (run on your MAC)

After the one-time setup, ship changes with a single command:

```bash
./deploy/deploy.sh
```

It syncs backend code, rebuilds + syncs the frontend, reinstalls deps, restarts
the API, and health-checks it.

---

## Later: domain + HTTPS

On a bare IP you can't get a Let's Encrypt cert. Once you point a domain at the
box, update `server_name` in the nginx config and run:

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d your.domain.com
```

Also add `443` to the EC2 security group and update `CORS_ORIGINS` to the
`https://` URL.

---

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Home page returns **500** (`stat() ... /frontend/dist/index.html Permission denied` in `/var/log/nginx/error.log`) | `/home/ubuntu` is `0750`, nginx (`www-data`) can't traverse → `chmod o+x /home/ubuntu` |
| Site loads but API calls 502 | uvicorn down → `journalctl -u metaproject-api -e` |
| Chat answer appears all-at-once, not streaming | `proxy_buffering off;` missing → check nginx site, `nginx -t`, reload |
| 404 on page refresh of a sub-route | SPA fallback missing → `try_files ... /index.html` in nginx |
| API 500 on startup | `.env` missing/incorrect on the box, or RDS SG blocks EC2 |
| Voyage/Qdrant errors in logs | outbound HTTPS blocked, or keys not in the box's `.env` |
