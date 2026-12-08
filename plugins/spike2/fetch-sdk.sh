#!/bin/bash
# fetch-sdk.sh - the VPX plugin SDK headers (plugins/plugins) exactly as the
# VPX build you run was made with them. Prints the SDK directory to give CMake
# as VPX_PLUGIN_SDK.
#
#   ./fetch-sdk.sh <vpinball checkout> <commit> [dest]
#   ./fetch-sdk.sh --pinned [dest]
#
# The first form takes the headers from a clone of the VPX source. The commit
# is the one in a release's folder name
# (VPinballX_BGFX-10.9.0-7175-4fc7801e7-...). The scriptable API is marked as
# unstable in its own header, so a plugin built against another commit's
# headers may load and then misbehave.
#
# --pinned downloads the headers of the VPX build the Linux release is made
# for (PINNED_COMMIT below) from GitHub and checks each against its SHA-256,
# as installer/vpx_plugin_sdk.ps1 does for Windows. It needs no clone.
set -euo pipefail

PINNED_COMMIT=4fc7801e7            # VPX 10.9.0-7175, the tested Linux build
PINNED_HEADERS="
cdf932ac0b65c321be28eca24407a04c3009ae494806c6e30853fc347df61de3 MsgPlugin.h
5e162fa13169852c828ad98dbf8f8d9191c8531803d3c68a98e86bbd32bfc300 ControllerPlugin.h
46e98350f86e34936cc250824421de366e5dce5ecd1636ba904faddae537f4b0 LoggingPlugin.h
b947292e29f0f947177b45f09aecfb5db9e5fec5ae8c484c9535cdb90dab8a91 ScriptablePlugin.h
ab2a44c5a707c2615e15c4cb1cca0511bbb54bce5d1ffc9f045a5578b1c1cc24 VPXPlugin.h
9a2f5cf25b193f0d9843d1943c8e7adf1554ca7a7383f1d1b8b9d888c9016856 MediaPlugin.h
"

if [ "${1:-}" = --print-pinned ]; then
    echo "$PINNED_COMMIT"
    exit 0
fi

if [ "${1:-}" = --pinned ]; then
    dest=${2:-$(dirname "$0")/sdk/$PINNED_COMMIT}/plugins/plugins
    mkdir -p "$dest"
    while read -r sum name; do
        [ -n "$name" ] || continue
        if ! echo "$sum  $dest/$name" | sha256sum --check --status 2>/dev/null; then
            curl -fsSL --retry 3 -o "$dest/$name" \
                "https://raw.githubusercontent.com/vpinball/vpinball/$PINNED_COMMIT/plugins/plugins/$name"
            echo "$sum  $dest/$name" | sha256sum --check --status \
                || { echo "fetch-sdk: $name does not match VPX $PINNED_COMMIT" >&2; exit 1; }
        fi
    done <<< "$PINNED_HEADERS"
    echo "$(cd "$dest" && pwd)"
    exit 0
fi

src=${1:?usage: fetch-sdk.sh <vpinball checkout> <commit> [dest] | --pinned [dest]}
rev=${2:?usage: fetch-sdk.sh <vpinball checkout> <commit> [dest] | --pinned [dest]}
dest=${3:-$(dirname "$0")/sdk/$rev}
git -C "$src" cat-file -e "$rev^{commit}" 2>/dev/null \
    || { echo "fetch-sdk: $src has no commit $rev (git fetch there first)" >&2; exit 1; }
mkdir -p "$dest"
git -C "$src" archive "$rev" plugins/plugins | tar -x -C "$dest"
echo "$(cd "$dest/plugins/plugins" && pwd)"
