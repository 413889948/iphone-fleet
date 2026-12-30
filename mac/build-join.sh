#!/bin/bash
# Build only on a Mac. The directory passed here is private and outside the repository.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
out="${1:?supply an absolute private output directory}"
[[ "$out" = /* && "$out" != "$PWD"* ]] || exit 2
py="${PYTHON:-python3.12}"
tmp="$out/stage"
mkdir -p "$tmp"
export TMPDIR="$tmp" PYINSTALLER_CONFIG_DIR="$tmp/cache"
if [[ "${2:-}" != ui ]]; then
"$py" -B - "$tmp" <<'PY'
import ast, json, sys, shutil
from pathlib import Path
from site_config import IP, CERT_HOST
assert IP != "192.0.2.10", "Set a private site.json before building"
stage = Path(sys.argv[1])
(stage/"endpoint.json").write_text(json.dumps(dict(ip=IP, cert_host=CERT_HOST)))
source=ast.parse(Path("fleet_usb.py").read_text())
allowed=set("Stop require fingerprint hashes devices connect identify mount foreground exchange request probe running start wait_for_unlock".split())
def keep(node):
    if isinstance(node,(ast.Import,ast.ImportFrom)): return True
    if isinstance(node,ast.Assign): return node.targets[0].id in ("APP","MUX","PROJECT")
    return getattr(node,"name","") in allowed
source.body=[node for node in source.body if keep(node)]
(stage/"fleet_usb.py").write_text(ast.unparse(source))
shutil.copyfile("join_usb.py",stage/"join_usb.py")
template="\n".join([Path("wire.py").read_text(),Path("phone_transfer.py").read_text(),
                     "# DEVICE_CONFIG",Path("phone.py").read_text()])
(stage/"template.txt").write_text(template)
PY
(
cd "$tmp"
cp "$OLDPWD/mac/JoinAgent.spec" .
"$py" -m PyInstaller --noconfirm JoinAgent.spec

)
fi
if [[ "${2:-}" = helper ]]; then exit 0; fi
if [[ -e "$out/image" ]]; then echo "Select a clean image output directory"; exit 1; fi
echo '{"op":"selftest"}' | HOME="$tmp" "$tmp/dist/JoinAgent/JoinAgent"
app="$out/image/Fleet Join.app"
mkdir -p "$app/Contents/"{MacOS,Resources,Helpers}
ditto "$tmp/dist/JoinAgent" "$app/Contents/Resources/JoinAgent"
cp "$tmp/endpoint.json" "$app/Contents/Resources/"
"$py" -B - "$app" <<'PY'
import sys,plistlib
from pathlib import Path
info=dict(CFBundleName="Fleet Join", CFBundleIdentifier="local.fleet.usb-join",CFBundleExecutable="FleetJoin",
          CFBundlePackageType="APPL", CFBundleIconFile="Fleet",CFBundleVersion="1",CFBundleShortVersionString="1.0",
          LSMinimumSystemVersion="13.0", NSHighResolutionCapable=True)
(Path(sys.argv[1])/"Contents/Info.plist").write_bytes(plistlib.dumps(info))
PY
swiftc -parse-as-library -target "$(uname -m)-apple-macosx13.0" -module-cache-path "$tmp/modules" mac/FleetJoin.swift -o "$app/Contents/MacOS/FleetJoin"
mkdir -p "$tmp/Fleet.iconset"
swiftc -module-cache-path "$tmp/modules" mac/Icon.swift -o "$tmp/icon"
"$tmp/icon" "$tmp/Fleet.iconset"
iconutil -c icns "$tmp/Fleet.iconset" -o "$app/Contents/Resources/Fleet.icns"
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
ln -sfn /Applications "$out/image/Applications"
cp mac/Join-Help.txt "$out/image/使用说明.txt"
hdiutil create -ov -quiet -srcfolder "$out/image" -volname "Fleet Join" -format UDZO "$out/Fleet-Join-$(uname -m).dmg"
