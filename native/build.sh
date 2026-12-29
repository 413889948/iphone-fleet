#!/bin/bash
# Run in a clean build directory. See docs/native.md for pinned upstream versions.
set -euo pipefail
shopt -s nullglob
base="$(cd "$(dirname "$0")" && pwd)"
export CLANG_MODULE_CACHE_PATH="$PWD/cache/clang"
mkdir -p "$CLANG_MODULE_CACHE_PATH"
check_hash(){ [[ "$(shasum -a 256 "$1" | cut -d' ' -f1)" == "$2" ]] || { echo "Unexpected input: $1" >&2; exit 1; }; }
check_hash ../src/native/airplay/receiver.c fe57365f49c1163531937373c70e45cd9c8e4ca11ad23c9fec16aa1bcbd3b3b0
if ! grep -q 'manina_peer_allowed' current/lib/httpd.c; then
  head -31 ../src/native/airplay/peer.patch | (cd current && patch -p1 -N --batch)
fi
grep -q 'if (!manina_peer_allowed' current/lib/httpd.c
grep -q 'if (!manina_peer_allowed' current/lib/raop_rtp_mirror.c
python3 "$base/adapt.py"
clang -O2 -DPLIST_210 -DPLIST_230 -Wno-deprecated-declarations -DOPENSSL_API_COMPAT=0x10101000L -DEXTERNAL_DNS_SD -DUXPLAY_HAVE_APPLE_P2P -Icurrent/lib -Icurrent/lib/llhttp -Icurrent/lib/playfair -Icurrent/lib/fairplay_v2 -Iopenssl@3/include -Ilibplist/include current/lib/*.c current/lib/{llhttp,playfair,fairplay_v2,dns_sd}/*.c receiver.c libplist/lib/libplist-2.0.a openssl@3/lib/libcrypto.a -framework Security -framework CoreFoundation -o receiver-current
shasum -a 256 receiver-current
