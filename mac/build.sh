#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
PY="${PYTHON:-python3.12}"
"$PY" -B -c 'import sys,client,pymobiledevice3.usbmux; assert sys.version_info >= (3, 11)'
work="$(mktemp -d "${TMPDIR:-/tmp}/fleet-build.XXXXXXXX")"
trap 'rm -rf "$work"' EXIT
app="$work/Fleet USB.app"
dest="$HOME/Applications/Fleet USB.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$HOME/Applications"
"$PY" -B - "$app" <<'PY'
import sys,json,plistlib,os
from pathlib import Path
p=Path(sys.argv[1])/"Contents"
info=dict(CFBundleExecutable="FleetUSB", CFBundleName="Fleet USB", CFBundleIconFile="Fleet",
    CFBundleIdentifier="local.fleet.usb-recovery", CFBundlePackageType="APPL",
    CFBundleVersion="1", CFBundleShortVersionString="1.0", LSMinimumSystemVersion="13.0",
    NSRemovableVolumesUsageDescription="读取本机已配置的 USB 工具依赖和开发者镜像。")
(p/"Info.plist").write_bytes(plistlib.dumps(info))
modules = os.environ.get("FLEET_USB_MODULES","")
if modules and not all(Path(m).is_absolute() for m in modules.split(os.pathsep)): sys.exit("Use an absolute dependency path")
(p/"Resources/runtime.json").write_text(json.dumps(dict(
    root=str(Path.cwd()), python=sys.executable, modules=modules)))
PY
swiftc -parse-as-library -target "$(uname -m)-apple-macosx13.0" \
  -module-cache-path "$work/cache" mac/FleetUSB.swift -o "$app/Contents/MacOS/FleetUSB"
mkdir "$work/Fleet.iconset"
swiftc -module-cache-path "$work/cache" mac/Icon.swift -o "$work/draw"
"$work/draw" "$work/Fleet.iconset"
iconutil -c icns "$work/Fleet.iconset" -o "$app/Contents/Resources/Fleet.icns"
/usr/bin/codesign --force --sign - "$app"
if test -e "$dest"; then
  test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$dest/Contents/Info.plist")" = local.fleet.usb-recovery
  test ! -e "$dest.previous" || { echo "Move previous backup first: $dest.previous"; exit 1; }
  mv "$dest" "$dest.previous"
fi
/usr/bin/ditto --norsrc "$app" "$dest"
/usr/bin/codesign --verify --strict "$dest"
echo "$dest"
