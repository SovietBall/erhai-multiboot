#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-2-Clause-Patent
# Build SHNGDATA Wizard.app (native ARM64 SwiftUI) and optional DMG on macOS.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUTDIR="${1:-$HERE/dist}"
APP_NAME="SHNGDATA Wizard"
APP_DIR="$OUTDIR/$APP_NAME.app"
VERSION="${SHNG_WIZARD_VERSION:-0.3.3}"

rm -rf "$APP_DIR"
mkdir -p "$APP_DIR/Contents/MacOS" "$APP_DIR/Contents/Resources"

echo "Compiling $APP_NAME ($VERSION, arm64)..."
swiftc \
    -O -whole-module-optimization \
    -target arm64-apple-macosx14.0 \
    -framework SwiftUI -framework AppKit -framework Foundation \
    "$HERE/Sources/Strings.swift" \
    "$HERE/Sources/DiskService.swift" \
    "$HERE/Sources/ContentView.swift" \
    "$HERE/Sources/SHNGDATAWizardApp.swift" \
    -o "$APP_DIR/Contents/MacOS/SHNGDATAWizard"

echo "Generating app icon..."
ICONSET="$OUTDIR/AppIcon.iconset"
rm -rf "$ICONSET"
mkdir -p "$ICONSET"
swift "$HERE/make_icon.swift" "$OUTDIR/icon_1024.png"
for sz in 16 32 128 256 512; do
    sips -z "$sz" "$sz" "$OUTDIR/icon_1024.png" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
    sz2=$((sz * 2))
    sips -z "$sz2" "$sz2" "$OUTDIR/icon_1024.png" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP_DIR/Contents/Resources/AppIcon.icns"
rm -rf "$ICONSET" "$OUTDIR/icon_1024.png"

cat >"$APP_DIR/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>zh_CN</string>
    <key>CFBundleDisplayName</key>
    <string>SHNGDATA Wizard</string>
    <key>CFBundleExecutable</key>
    <string>SHNGDATAWizard</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundleIdentifier</key>
    <string>io.erhai.shngdata-wizard</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>SHNGDATA Wizard</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>${VERSION}</string>
    <key>CFBundleVersion</key>
    <string>${VERSION}</string>
    <key>LSMinimumSystemVersion</key>
    <string>14.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
EOF

# Ad-hoc local signature so macOS launches cleanly without developer cert
codesign --force --deep --sign - "$APP_DIR"

echo "Built $APP_DIR"
if [[ "${BUILD_DMG:-0}" == "1" ]]; then
    DMG="$OUTDIR/SHNGDATA-Wizard-${VERSION}-arm64.dmg"
    rm -f "$DMG"
    STAGE="$OUTDIR/dmg-stage"
    rm -rf "$STAGE"
    mkdir -p "$STAGE"
    cp -R "$APP_DIR" "$STAGE/"
    ln -s /Applications "$STAGE/Applications"
    hdiutil create -volname "SHNGDATA Wizard" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null
    rm -rf "$STAGE"
    echo "Built $DMG"
fi
