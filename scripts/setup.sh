#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKIP_WEB=0
RESET_DATA=0

for arg in "$@"; do
  case "$arg" in
    --skip-web) SKIP_WEB=1 ;;
    --reset-data) RESET_DATA=1 ;;
    *) echo "Unknown option: $arg"; exit 2 ;;
  esac
done

echo "=== Embodied Paper Hub - macOS/Linux One-Click Setup ==="
echo "Workspace: $REPO_ROOT"
cd "$REPO_ROOT"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 (3.11+) not found in PATH." >&2
  exit 1
fi
echo "[OK] $(python3 --version)"

if command -v uv >/dev/null 2>&1; then
  echo "[1/4] Creating .venv and installing Python dependencies via uv..."
  [ -x ".venv/bin/python" ] || uv venv .venv
  uv pip install --python ".venv/bin/python" -r requirements.txt
else
  echo "[1/4] Creating .venv and installing Python dependencies via pip..."
  [ -x ".venv/bin/python" ] || python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
fi

if [ "$SKIP_WEB" -eq 0 ]; then
  if command -v npm >/dev/null 2>&1; then
    echo "[2/4] Installing web/ dependencies via npm..."
    (cd web && npm install)
  else
    echo "[WARN] npm not found. Install Node.js 20+ if you want to build/preview web/ locally."
  fi
fi

if [ ! -f "config.yaml" ] && [ -f "config.example.yaml" ]; then
  cp config.example.yaml config.yaml
  echo "[3/4] Created local config.yaml from config.example.yaml (gitignored)."
  echo "      Tip: Edit config.yaml to set your GitHub Pages origin (https://<your-username>.github.io)."
else
  echo "[3/4] Keeping existing local config.yaml."
fi

if [ "$RESET_DATA" -eq 1 ]; then
  echo "[OPT] Resetting data/digests, data/figures, archive/, index.json, and pushed_papers.json..."
  rm -rf data/digests/*.json data/figures/* archive/*.md
  NOW_ISO="$(date -Iseconds)"
  printf '{\n  "updated_at": "%s",\n  "total_days": 0,\n  "total_papers": 0,\n  "dates": []\n}\n' "$NOW_ISO" > data/index.json
  printf '{\n  "updated_at": "%s",\n  "entries": []\n}\n' "$NOW_ISO" > data/pushed_papers.json
  echo "[OK] Fresh empty data ledger initialized."
fi

echo "[4/4] Checking official local CLI (agy / gemini)..."
if command -v agy >/dev/null 2>&1 || [ -x "$HOME/.local/bin/agy" ]; then
  echo "[OK] Antigravity CLI (agy) detected."
elif command -v gemini >/dev/null 2>&1; then
  echo "[OK] Gemini CLI (gemini) detected. Set cli.provider: 'gemini' in config.yaml to use it."
else
  echo "[WARN] Neither 'agy' nor 'gemini' CLI was detected on PATH."
  echo "  Install Antigravity CLI: curl -fsSL https://antigravity.google/cli/install.sh | bash"
  echo "  Then run 'agy' once to sign in."
fi

echo ""
echo "=== Setup Complete! Next Steps ==="
echo "  1. Start local Side Chat Bridge:  .venv/bin/python -m backend.bridge_server"
echo "  2. Run a dry-run paper digest:    .venv/bin/python scripts/daily_digest.py --dry-run --max-papers 4"
echo "  3. Enable 09:30 daily schedule:   ./scripts/install_schedule_unix.sh --time 09:30"
