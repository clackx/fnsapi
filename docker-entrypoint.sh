#!/bin/sh
set -e

VENV_DIR="/opt/venv"
REQ_FILE="/app/requirements.txt"
HASH_FILE="$VENV_DIR/.requirements.sha256"

mkdir -p "$VENV_DIR"
CURRENT_HASH="$(sha256sum "$REQ_FILE" | cut -d ' ' -f1)"

if [ ! -x "$VENV_DIR/bin/python" ] || [ "$(cat "$HASH_FILE" 2>/dev/null || true)" != "$CURRENT_HASH" ]; then
    echo "[entrypoint] Installing dependencies into $VENV_DIR (first run or requirements.txt changed)..."
    python -m venv "$VENV_DIR"
    "$VENV_DIR/bin/pip" install --no-cache-dir --upgrade pip
    "$VENV_DIR/bin/pip" install --no-cache-dir -r "$REQ_FILE"
    echo "$CURRENT_HASH" > "$HASH_FILE"
else
    echo "[entrypoint] Dependencies already installed in $VENV_DIR, skipping."
fi

exec "$VENV_DIR/bin/python" "$@"
