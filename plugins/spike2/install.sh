#!/bin/bash
# install.sh <VPX folder> [vpinball checkout] - install the SPIKE 2 plugin into
# the Linux VPX 10.9 in <VPX folder>.
#
#   ./install.sh ~/VPX/VPinballX_BGFX-10.9.0-7175-4fc7801e7-linux-x64-Release
#   ./install.sh ~/VPX/VPinballX_BGFX-10.9.0-<build>-<commit>-linux-x64-Release ~/src/vpinball
#
# 1. The plugin must be built against the plugin headers of the VPX it goes
#    into: VPX's plugin API is not stable between builds. The commit in the
#    VPX folder's name says which build it is (fetch-sdk.sh).
#    - A Linux release ships the plugin prebuilt (prebuilt/<commit>/spike2).
#      It is used for every VPX build with the same headers: the builds
#      fetch-sdk.sh knows, with no network, and any other whose headers,
#      downloaded from GitHub, turn out to be the same.
#    - Otherwise it is built here (needs cmake and g++) against that build's
#      headers, downloaded from GitHub, or taken from a vpinball checkout
#      when one is given.
# 2. The plugin folder (the library and plugin.cfg) is linked into the VPX
#    folder's plugins/spike2, so a rebuild needs no reinstall.
# 3. [Plugin.Spike2] Enable = 1 is set in VPinballX.ini (VPX_INI, or VPX's
#    default ~/.local/share/VPinballX/10.9/VPinballX.ini), after a copy of the
#    ini is saved beside it as VPinballX.ini.before-spike2.
#
# Run it again after updating VPX to a new build.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
usage="usage: install.sh <VPX folder> [vpinball checkout]"
vpx=${1:?$usage}
src=${2:-}
vpx=$(cd "$vpx" && pwd)
ini=${VPX_INI:-$HOME/.local/share/VPinballX/10.9/VPinballX.ini}
sdk_tool=$here/fetch-sdk.sh
pinned=$("$sdk_tool" --print-pinned)
prebuilt=$here/prebuilt/$pinned/spike2

[ -x "$vpx/VPinballX_BGFX" ] || [ -x "$vpx/VPinballX_GL" ] \
    || { echo "install: $vpx has no VPinballX_BGFX or VPinballX_GL" >&2; exit 1; }
# VPinballX_BGFX-10.9.0-7175-4fc7801e7-linux-x64-Release: the commit is the
# hex field after the build number
rev=$(basename "$vpx" | sed -nE 's/^VPinballX_[A-Za-z]+-[0-9.]+-[0-9]+-([0-9a-f]{7,40})-.*/\1/p')
[ -n "$rev" ] || { echo "install: can't read VPX's commit from the folder name $(basename "$vpx")" >&2; exit 1; }
plugin=
if [ -n "$src" ]; then
    if ! git -C "$src" cat-file -e "$rev^{commit}" 2>/dev/null; then
        echo "install: fetching $rev in $src"
        git -C "$src" fetch --quiet origin
    fi
    sdk=$("$sdk_tool" "$src" "$rev")
elif "$sdk_tool" --known "$rev"; then
    if [ -f "$prebuilt/plugin-spike2.so" ]; then
        plugin=$prebuilt
        echo "install: using the prebuilt plugin (VPX $rev is known to have its plugin headers)"
    else
        sdk=$("$sdk_tool" --pinned)
    fi
else
    echo "install: VPX $rev isn't a build known here; downloading its plugin headers"
    if ! sdk=$("$sdk_tool" --for "$rev"); then
        echo "install: no plugin headers for VPX $rev. Connect to the network, or give a vpinball checkout: $usage" >&2
        exit 1
    fi
    if "$sdk_tool" --matches "$sdk" && [ -f "$prebuilt/plugin-spike2.so" ]; then
        plugin=$prebuilt
        echo "install: using the prebuilt plugin (VPX $rev has the same plugin headers)"
    fi
fi
if [ -z "$plugin" ]; then
    command -v cmake >/dev/null && command -v g++ >/dev/null \
        || { echo "install: building the plugin for VPX $rev needs cmake and g++" >&2; exit 1; }
    cmake -S "$here" -B "$here/build" -DCMAKE_BUILD_TYPE=Release -DVPX_PLUGIN_SDK="$sdk" >/dev/null
    cmake --build "$here/build" --parallel
    plugin=$here/build/spike2
    echo "install: built for VPX $rev"
fi

mkdir -p "$vpx/plugins"
dest=$vpx/plugins/spike2
if [ -L "$dest" ]; then
    rm "$dest"
elif [ -e "$dest" ]; then
    echo "install: $dest exists and is not a link; move it away first" >&2
    exit 1
fi
ln -s "$plugin" "$dest"
echo "install: $dest -> $plugin"

if [ ! -f "$ini" ]; then
    echo "install: no $ini yet: run VPX once, then run this again (or set VPX_INI)" >&2
    exit 1
fi
python3 - "$ini" <<'EOF'
import os, re, shutil, sys
path = sys.argv[1]
with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
    text = f.read()
nl = "\r\n" if "\r\n" in text else "\n"
lines = text.splitlines()
head = next((i for i, l in enumerate(lines) if l.strip().lower() == "[plugin.spike2]"), None)
if head is None:
    if lines and lines[-1].strip():
        lines.append("")
    lines += ["[Plugin.Spike2]", "Enable = 1"]
else:
    end = next((i for i in range(head + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    at = next((i for i in range(head + 1, end) if re.match(r"\s*Enable\s*=", lines[i], re.I)), None)
    if at is not None and re.match(r"\s*Enable\s*=\s*1\s*$", lines[at]):
        print("install: already enabled in %s" % path)
        sys.exit(0)
    if at is None:
        lines.insert(head + 1, "Enable = 1")
    else:
        lines[at] = "Enable = 1"
if not os.path.exists(path + ".before-spike2"):
    shutil.copyfile(path, path + ".before-spike2")
with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
    f.write(nl.join(lines) + nl)
print("install: enabled in %s (the old one is %s.before-spike2)" % (path, path))
EOF
