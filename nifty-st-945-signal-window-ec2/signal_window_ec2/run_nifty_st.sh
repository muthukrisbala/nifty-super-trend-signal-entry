#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/ubuntu/nifty-st-945-signal-window-ec2"
ENV_FILE="$PROJECT_DIR/.env"
LOG_FILE="/var/log/nifty_signal_window.log"

cd "$PROJECT_DIR"
source "$PROJECT_DIR/.venv/bin/activate"

# --interval is optional; uses LOOP_INTERVAL_SECONDS if omitted
exec nohup python -m signal_window_ec2.runner loop --env "$ENV_FILE" >>"$LOG_FILE" 2>&1 &
