#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="$REPO_ROOT/build/macos"
DIST_DIR="$REPO_ROOT/dist"
PYINSTALLER_DIST="$BUILD_DIR/pyinstaller_dist"
PYINSTALLER_WORK="$BUILD_DIR/pyinstaller_work"
DMG_STAGE="$BUILD_DIR/dmg_stage"
APP_NAME="Anki Agent"
APP_BUNDLE="$PYINSTALLER_DIST/$APP_NAME.app"
DMG_PATH="$DIST_DIR/AnkiAgent-macOS.dmg"
PYTHON_BIN="${PYTHON_BIN:-python3}"

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "Error: build_macos.sh must run on macOS." >&2
    exit 1
fi

echo "[1/5] Cleaning previous macOS build artifacts..."
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR" "$DIST_DIR" "$DMG_STAGE"

ICON_ARGS=()
ICON_SRC="$REPO_ROOT/assets/toast_img.jpg"
if [[ -f "$ICON_SRC" ]] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
    echo "[2/5] Generating AppIcon.icns from assets/toast_img.jpg..."
    ICONSET="$BUILD_DIR/AppIcon.iconset"
    ICNS_FILE="$BUILD_DIR/AppIcon.icns"
    mkdir -p "$ICONSET"
    for size in 16 32 128 256 512; do
        sips -s format png -z "$size" "$size" "$ICON_SRC" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null 2>&1 || true
        double=$((size * 2))
        sips -s format png -z "$double" "$double" "$ICON_SRC" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null 2>&1 || true
    done
    if iconutil -c icns "$ICONSET" -o "$ICNS_FILE" >/dev/null 2>&1; then
        ICON_ARGS=(--icon "$ICNS_FILE")
    else
        echo "Warning: iconutil failed; continuing without custom .icns icon."
    fi
else
    echo "[2/5] Skipping .icns icon generation (tools or icon missing)."
fi

echo "[3/5] Building $APP_NAME.app with PyInstaller..."
"$PYTHON_BIN" -m PyInstaller \
    --noconfirm \
    --clean \
    --windowed \
    --onedir \
    --name "$APP_NAME" \
    --osx-bundle-identifier "com.ankiparser.agent" \
    --paths "$REPO_ROOT/src" \
    --add-data "$ICON_SRC:assets" \
    --distpath "$PYINSTALLER_DIST" \
    --workpath "$PYINSTALLER_WORK" \
    --specpath "$BUILD_DIR" \
    --exclude-module win11toast \
    --exclude-module winrt \
    --exclude-module mcp \
    --exclude-module uvicorn \
    --exclude-module starlette \
    --exclude-module ruff \
    --exclude-module typer \
    --exclude-module rich \
    --exclude-module smart_commit_tool \
    "${ICON_ARGS[@]}" \
    "$REPO_ROOT/installer/worker_entry.py"

if [[ ! -d "$APP_BUNDLE" ]]; then
    echo "Error: expected app bundle not found at $APP_BUNDLE" >&2
    exit 1
fi

echo "[4/5] Configuring background-only Info.plist and ad-hoc signing..."
PLIST="$APP_BUNDLE/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Delete :LSUIElement" "$PLIST" >/dev/null 2>&1 || true
/usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString 0.1.0" "$PLIST" >/dev/null 2>&1 \
    || /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string 0.1.0" "$PLIST"

# Ad-hoc signature is required for Apple Silicon (arm64) Macs to launch the bundle.
if command -v codesign >/dev/null 2>&1; then
    codesign --force --deep --sign - "$APP_BUNDLE"
fi

echo "[5/5] Packaging $DMG_PATH..."
cp -R "$APP_BUNDLE" "$DMG_STAGE/$APP_NAME.app"
ln -s /Applications "$DMG_STAGE/Applications"

cat > "$DMG_STAGE/README-macOS.txt" <<'EOF'
Anki Agent for macOS
====================

1. Drag "Anki Agent.app" into the "Applications" folder.
2. Open "Anki Agent.app" once from Applications.
   - If macOS Gatekeeper warns about an unidentified developer, allow it in:
     System Settings -> Privacy & Security -> Open Anyway
     (or run: xattr -cr "/Applications/Anki Agent.app")
3. On first launch, Anki Agent asks for your permission to start automatically at login.
   - Enable autostart manually:
     "/Applications/Anki Agent.app/Contents/MacOS/Anki Agent" --enable-autostart
   - Disable autostart manually:
     "/Applications/Anki Agent.app/Contents/MacOS/Anki Agent" --disable-autostart
4. Logs are stored at:
   ~/Library/Logs/AnkiParser/worker.log
5. Optional .env config can be placed at:
   ~/Library/Application Support/AnkiParser/.env
EOF

rm -f "$DMG_PATH"
hdiutil create \
    -volname "$APP_NAME" \
    -srcfolder "$DMG_STAGE" \
    -ov \
    -format UDZO \
    "$DMG_PATH"

SIZE_MB=$(du -m "$DMG_PATH" | awk '{print $1}')
echo ""
echo "Build complete: $DMG_PATH (~${SIZE_MB} MB)"
