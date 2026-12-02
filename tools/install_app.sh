#!/bin/bash
# Build ~/Applications/粤提示.app (menu-bar app, no Dock icon) and open it at login.
#   tools/install_app.sh
# First start: allow 粤提示 in System Settings → Privacy & Security → Accessibility
# (and Input Monitoring for the ⌃⌥ hotkeys), then quit and reopen it from the menu-bar icon.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
APP="$HOME/Applications/粤提示.app"
ID="io.github.ziyang-xu.yuetype"

[ -x "$REPO/.venv/bin/python" ] || (cd "$REPO" && uv sync)

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>粤提示</string>
  <key>CFBundleDisplayName</key><string>粤提示</string>
  <key>CFBundleIdentifier</key><string>$ID</string>
  <key>CFBundleExecutable</key><string>launcher</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSUIElement</key><true/>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSMicrophoneUsageDescription</key><string>发音练习需要录下你的读音。</string>
</dict></plist>
PLIST
cat > "$APP/Contents/MacOS/launcher" <<LAUNCH
#!/bin/bash
export YUETYPE_APP="$APP"
mkdir -p "\$HOME/Library/Logs"
cd "$REPO"
exec "$REPO/.venv/bin/python" -m yuetype.app >> "\$HOME/Library/Logs/yuetype.log" 2>&1
LAUNCH
chmod +x "$APP/Contents/MacOS/launcher"
/usr/bin/python3 -E "$REPO/tools/make_icon.py" "$APP/Contents/Resources/AppIcon.icns" "粵" "#f08a3c" "#c4561a"

AGENT="$HOME/Library/LaunchAgents/$ID.plist"
mkdir -p "$(dirname "$AGENT")"
cat > "$AGENT" <<AG
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$ID</string>
  <key>ProgramArguments</key><array><string>/usr/bin/open</string><string>-g</string><string>$APP</string></array>
  <key>RunAtLoad</key><true/>
</dict></plist>
AG
echo "installed $APP (opens at login). Start it now:  open \"$APP\""
