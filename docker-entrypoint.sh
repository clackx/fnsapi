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

# Persist pip's download cache on the same bind-mounted dir as the venv, so a
# flaky mirror (timeouts/reset connections) doesn't force re-downloading
# large wheels (e.g. torch/cuda, hundreds of MB each) from scratch on every
# crash+restart - only genuinely new/changed packages hit the network again.
export PIP_CACHE_DIR="$VENV_DIR/.pip-cache"
PIP_RETRY_ATTEMPTS=5

# Runs "pip install $*", retrying the whole command a few times if it fails
# (e.g. a mirror connection reset mid-download). Safe under `set -e`: pip's
# own retries/timeout are also bumped since the default timeout is too short
# for a slow/overloaded mirror. Already-installed and already-cached packages
# are skipped by pip itself, so each retry effectively resumes rather than
# starting over.
pip_install() {
    attempt=1
    while ! "$VENV_DIR/bin/pip" install --retries 10 --timeout 60 "$@"; do
        if [ "$attempt" -ge "$PIP_RETRY_ATTEMPTS" ]; then
            echo "[entrypoint] pip install failed after $PIP_RETRY_ATTEMPTS attempts, giving up." >&2
            return 1
        fi
        attempt=$((attempt + 1))
        echo "[entrypoint] pip install failed (attempt $attempt/$PIP_RETRY_ATTEMPTS), retrying in 5s..."
        sleep 5
    done
}

if [ ! -x "$VENV_DIR/bin/python" ] || [ "$(cat "$HASH_FILE" 2>/dev/null || true)" != "$CURRENT_HASH" ]; then
    echo "[entrypoint] Installing dependencies into $VENV_DIR (first run or requirements.txt changed)..."
    python -m venv "$VENV_DIR"
    pip_install --upgrade pip

    # torch/torchvision come from the CPU-only PyTorch index instead of the
    # regular one: the GPU build pulls in ~7GB of nvidia-cuda-* wheels that
    # this container can't use anyway (no GPU passthrough configured), and
    # the largest of them (nvidia-cublas-cu12) is exactly what tends to time
    # out on slow/unstable mirrors. Versions still come from requirements.txt
    # (kept there as the pinned source of truth) so a version bump there is
    # still picked up by the hash check above.
    #
    # --no-deps is deliberate: without it, pip also resolves torch's own
    # dependencies (filelock, sympy, networkx, pillow, numpy, ...) against
    # this same index - and PyTorch's index doesn't mirror those itself, it
    # points straight at files.pythonhosted.org for them, a host that's not
    # (and needn't be) in PIP_TRUSTED_HOST. Every one of those packages is
    # already pinned in requirements.txt anyway and gets installed properly
    # from the regular mirror in the next step.
    TORCH_INDEX_URL="${TORCH_INDEX_URL:-https://download.pytorch.org/whl/cpu}"
    TORCH_SPECS="$(grep -E '^(torch|torchvision)==' "$REQ_FILE")"
    if [ -n "$TORCH_SPECS" ]; then
        pip_install --no-deps $TORCH_SPECS --index-url "$TORCH_INDEX_URL"
    fi

    # Rest of the dependencies, from the regular (possibly mirrored) index -
    # torch/torchvision are excluded here since they were just installed
    # above from the CPU-only index; leaving them in would let this step
    # pull the GPU build for them instead.
    FILTERED_REQ_FILE="$(mktemp)"
    grep -v -E '^(torch|torchvision)==' "$REQ_FILE" > "$FILTERED_REQ_FILE"
    pip_install -r "$FILTERED_REQ_FILE"
    rm -f "$FILTERED_REQ_FILE"

    echo "$CURRENT_HASH" > "$HASH_FILE"

    if [ -f "$QRDET_MODEL_SRC" ]; then
        # Importing qrdet pulls in ultralytics, which on its first run ever
        # prints a multi-line settings-file banner to stdout - take only the
        # last line (our own print(), which always runs after those import
        # side effects finish) so that banner doesn't end up inside the path.
        QRDET_PKG_DIR="$("$VENV_DIR/bin/python" -c 'import qrdet, os; print(os.path.dirname(qrdet.__file__))' | tail -n 1)"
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
