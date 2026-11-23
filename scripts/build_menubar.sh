#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
SRC_DIR="$ROOT_DIR/macos/AgyUsageBar"
APP_DIR="$ROOT_DIR/dist/AgyUsageBar.app"

AGY_BIN="$(command -v agy-usage || true)"
PY_BIN="$(command -v python3 || true)"

if [[ -z "$PY_BIN" ]]; then
    echo "Error: python3 not found in PATH" >&2
    exit 1
fi

rm -rf "$APP_DIR"
mkdir -p "$APP_DIR/Contents/MacOS" "$APP_DIR/Contents/Resources"

swiftc -O -parse-as-library \
    -framework AppKit \
    -framework SwiftUI \
    -o "$APP_DIR/Contents/MacOS/AgyUsageBar" \
    "$SRC_DIR"/*.swift

"$PY_BIN" - "$SRC_DIR/Info.plist.template" "$APP_DIR/Contents/Info.plist" "$AGY_BIN" "$PY_BIN" <<'PY'
import sys
from pathlib import Path

tpl_path, out_path, agy_bin, py_bin = sys.argv[1:5]
content = Path(tpl_path).read_text(encoding="utf-8")
content = content.replace("__AGY_USAGE_BIN__", agy_bin).replace("__PYTHON_BIN__", py_bin)
Path(out_path).write_text(content, encoding="utf-8")
PY

if command -v codesign >/dev/null 2>&1; then
    codesign --force --deep --sign - "$APP_DIR"
fi

echo "Built $APP_DIR"
