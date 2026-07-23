#!/usr/bin/env bash
#
# Repeatable deploy for Metaproject -> EC2.
# Run from the repo root on your Mac:  ./deploy/deploy.sh
#
# It (1) syncs backend code, (2) builds the frontend locally and syncs the
# static bundle, (3) installs deps and restarts the API service on the box.
# Secrets (.env), the venv, and node_modules are never touched on the server.
#
# Override any of these via env vars, e.g.:  HOST=ubuntu@1.2.3.4 ./deploy/deploy.sh
set -euo pipefail

# Default KEY points at the real (space-containing) path on this Mac; override
# with KEY=/path/to/key.pem if it lives elsewhere.
KEY="${KEY:-/Users/riteshambastha/Documents/Claude/Projects/Meta Nailbiter Project/clair-meta-key.pem}"
HOST="${HOST:-ubuntu@34.220.165.77}"
REMOTE="${REMOTE:-/home/ubuntu/metaproject}"

cd "$(dirname "$0")/.."   # repo root

if [[ ! -f "$KEY" ]]; then
    echo "ERROR: SSH key not found: $KEY" >&2
    echo "Set KEY=/path/to/key.pem (see deploy/README.md)." >&2
    exit 1
fi

# rsync's -e and the SSH command string are word-split on spaces, and macOS's
# bundled rsync doesn't honor quotes inside them -- so a key path containing
# spaces ("Meta Nailbiter Project") breaks the whole deploy. Copy the key to a
# space-free temp file (0600) for the duration of the run and delete it on exit.
SAFE_KEY="$KEY"
if [[ "$KEY" == *" "* ]]; then
    SAFE_KEY="$(mktemp -t clair-meta-key.XXXXXX)"
    trap 'rm -f "$SAFE_KEY"' EXIT
    install -m 600 "$KEY" "$SAFE_KEY"
fi
SSH="ssh -i ${SAFE_KEY}"

echo "==> [1/4] Syncing backend code to ${HOST}:${REMOTE}/backend"
rsync -avz --delete -e "${SSH}" \
    --exclude '.venv' \
    --exclude '.env' \
    --exclude '__pycache__' \
    --exclude '*.pyc' \
    backend/ "${HOST}:${REMOTE}/backend/"

echo "==> [2/4] Building frontend (npm run build)"
( cd frontend && npm ci && npm run build )

echo "==> [3/4] Syncing built frontend bundle"
$SSH "${HOST}" "mkdir -p ${REMOTE}/frontend/dist"
rsync -avz --delete -e "${SSH}" frontend/dist/ "${HOST}:${REMOTE}/frontend/dist/"

echo "==> [4/4] Installing deps + restarting API"
$SSH "${HOST}" "cd ${REMOTE}/backend \
    && .venv/bin/pip install -q -r requirements.txt \
    && sudo systemctl restart metaproject-api \
    && sleep 7 \
    && sudo systemctl --no-pager --lines=0 status metaproject-api | head -n 4 \
    && curl -fsS http://127.0.0.1:8000/ && echo ' <- API healthy'"

echo "==> Done. Visit http://${HOST#*@}/"
