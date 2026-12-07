#!/usr/bin/env bash
set -euo pipefail

TIME_STR="09:30"
UNINSTALL=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --time)
      TIME_STR="${2:-09:30}"
      shift 2
      ;;
    --uninstall)
      UNINSTALL=1
      shift
      ;;
    *)
      echo "Usage: $0 [--time HH:MM] [--uninstall]" >&2
      exit 1
      ;;
  esac
done

if [[ ! "$TIME_STR" =~ ^([01][0-9]|2[0-3]):([0-5][0-9])$ ]]; then
  echo "Invalid --time '$TIME_STR'. Expected 24-hour HH:MM format." >&2
  exit 1
fi

HOUR="${BASH_REMATCH[1]}"
MINUTE="${BASH_REMATCH[2]}"
HOUR_NUM=$((10#$HOUR))
MINUTE_NUM=$((10#$MINUTE))

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PYTHON_BIN="$REPO_ROOT/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="$(command -v python3 || command -v python)"
fi
LOG_DIR="$REPO_ROOT/cache/logs"
LOG_FILE="$LOG_DIR/daily_digest.log"
OS_NAME="$(uname -s)"

if [[ "$OS_NAME" == "Darwin" ]]; then
  PLIST_DIR="$HOME/Library/LaunchAgents"
  PLIST_PATH="$PLIST_DIR/com.embodiedpaperhub.digest.plist"

  if [[ "$UNINSTALL" -eq 1 ]]; then
    if [[ -f "$PLIST_PATH" ]]; then
      launchctl unload "$PLIST_PATH" 2>/dev/null || true
      rm -f "$PLIST_PATH"
      echo "[OK] Removed macOS LaunchAgent: $PLIST_PATH"
    else
      echo "[INFO] LaunchAgent not found: $PLIST_PATH"
    fi
    exit 0
  fi

  mkdir -p "$PLIST_DIR" "$LOG_DIR"
  cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.embodiedpaperhub.digest</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PYTHON_BIN}</string>
    <string>${REPO_ROOT}/scripts/daily_digest.py</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${REPO_ROOT}</string>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>${HOUR_NUM}</integer>
    <key>Minute</key>
    <integer>${MINUTE_NUM}</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>${LOG_FILE}</string>
  <key>StandardErrorPath</key>
  <string>${LOG_FILE}</string>
  <key>RunAtLoad</key>
  <false/>
</dict>
</plist>
EOF

  launchctl unload "$PLIST_PATH" 2>/dev/null || true
  launchctl load "$PLIST_PATH"
  echo "[OK] Installed macOS LaunchAgent at $PLIST_PATH (daily ${HOUR}:${MINUTE})"
  echo "     Log file: $LOG_FILE"
else
  CRON_MARKER="# EmbodiedPaperHub-DailyDigest"
  CURRENT_CRON="$(crontab -l 2>/dev/null || true)"
  CLEAN_CRON="$(printf '%s\n' "$CURRENT_CRON" | grep -vF "$CRON_MARKER" || true)"

  if [[ "$UNINSTALL" -eq 1 ]]; then
    printf '%s\n' "$CLEAN_CRON" | sed '/^[[:space:]]*$/d' | crontab -
    echo "[OK] Removed cron job ($CRON_MARKER)"
    exit 0
  fi

  mkdir -p "$LOG_DIR"
  CRON_LINE="${MINUTE_NUM} ${HOUR_NUM} * * * cd \"${REPO_ROOT}\" && mkdir -p \"${LOG_DIR}\" && \"${PYTHON_BIN}\" \"${REPO_ROOT}/scripts/daily_digest.py\" >> \"${LOG_FILE}\" 2>&1 ${CRON_MARKER}"
  {
    printf '%s\n' "$CLEAN_CRON" | sed '/^[[:space:]]*$/d'
    printf '%s\n' "$CRON_LINE"
  } | crontab -

  echo "[OK] Installed Linux cron job (${MINUTE_NUM} ${HOUR_NUM} * * *)"
  echo "     Log file: $LOG_FILE"
fi
