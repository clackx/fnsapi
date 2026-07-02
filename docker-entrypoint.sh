#!/bin/sh
set -e

VENV_DIR="/opt/venv"
REQ_FILE="/app/requirements.txt"
HASH_FILE="$VENV_DIR/.requirements.sha256"

# qrdet normally pulls this weights file from GitHub on first use; the
# download server may not be reachable from this host, so a copy ships
# with the repo and gets dropped into place instead.
QRDET_MODEL_SRC="/app/models/qrdet-m.pt"
QRDET_MODEL_NAME="qrdet-m.pt"
QRDET_RELEASE_URL="https://github.com/Eric-Canas/qrdet/releases/download/v2.0_release"

mkdir -p "$VENV_DIR"
CURRENT_HASH="$(sha256sum "$REQ_FILE" | cut -d ' ' -f1)"

if [ ! -x "$VENV_DIR/bin/python" ] || [ "$(cat "$HASH_FILE" 2>/dev/null || true)" != "$CURRENT_HASH" ]; then
    echo "[entrypoint] Installing dependencies into $VENV_DIR (first run or requirements.txt changed)..."
    python -m venv "$VENV_DIR"
    "$VENV_DIR/bin/pip" install --no-cache-dir --upgrade pip
    "$VENV_DIR/bin/pip" install --no-cache-dir -r "$REQ_FILE"
    echo "$CURRENT_HASH" > "$HASH_FILE"

    if [ -f "$QRDET_MODEL_SRC" ]; then
        QRDET_PKG_DIR="$("$VENV_DIR/bin/python" -c 'import qrdet, os; print(os.path.dirname(qrdet.__file__))')"
        QRDET_MODEL_DIR="$QRDET_PKG_DIR/.model"
        echo "[entrypoint] Placing pre-downloaded qrdet model into $QRDET_MODEL_DIR ..."
        mkdir -p "$QRDET_MODEL_DIR"
        cp "$QRDET_MODEL_SRC" "$QRDET_MODEL_DIR/$QRDET_MODEL_NAME"
        # Marks the weights as "already downloaded" from qrdet's point of view
        # (qrdet compares this file's contents against its release URL).
        printf '%s' "$QRDET_RELEASE_URL" > "$QRDET_MODEL_DIR/current_release.txt"
    else
        echo "[entrypoint] WARNING: $QRDET_MODEL_SRC not found, qrdet will try to download the model itself."
    fi
else
    echo "[entrypoint] Dependencies already installed in $VENV_DIR, skipping."
fi

exec "$VENV_DIR/bin/python" "$@"
