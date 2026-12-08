#!/bin/bash
# fetch-sdk.sh - the VPX plugin SDK headers (plugins/plugins) the plugin is
# built against. Prints the SDK directory to give CMake as VPX_PLUGIN_SDK.
#
#   ./fetch-sdk.sh --pinned [dest]              the headers the release is built with
#   ./fetch-sdk.sh --for <commit> [dest]        a VPX build's headers, from GitHub
#   ./fetch-sdk.sh <vpinball checkout> <commit> [dest]
#                                               a VPX build's headers, from a clone
#   ./fetch-sdk.sh --matches <sdk dir>          exit 0 if they are the pinned headers
#   ./fetch-sdk.sh --known <commit>             exit 0 if that VPX build is known
#                                               to have the pinned headers
#   ./fetch-sdk.sh --list-known                 the known builds: <commit> <version>
#   ./fetch-sdk.sh --check-known                download every known build's
#                                               headers and check them (CI)
#   ./fetch-sdk.sh --print-pinned               the commit the release is built for
#
# WHAT MUST MATCH IS THE HEADERS, NOT THE COMMIT. VPX marks its scriptable
# plugin API as unstable, so a plugin built against other headers may load and
# then misbehave. But most VPX builds don't change these headers at all, and a
# plugin built against identical headers is the same plugin. So the release's
# prebuilt plugin serves every VPX build whose headers hash the same as
# PINNED_HEADERS. KNOWN_COMMITS lists the builds checked to have them, so an
# install for one of those needs no network.
#
# A commit is the one in a VPX release's folder name
# (VPinballX_BGFX-10.9.0-7175-4fc7801e7-...).
set -euo pipefail

PINNED_COMMIT=4fc7801e7            # VPX 10.9.0-7175: the prebuilt plugin's headers
KNOWN_COMMITS="
4fc7801e7 10.9.0-7175
6a54969e2 10.9.0-7267
"
PINNED_HEADERS="
cdf932ac0b65c321be28eca24407a04c3009ae494806c6e30853fc347df61de3 MsgPlugin.h
5e162fa13169852c828ad98dbf8f8d9191c8531803d3c68a98e86bbd32bfc300 ControllerPlugin.h
46e98350f86e34936cc250824421de366e5dce5ecd1636ba904faddae537f4b0 LoggingPlugin.h
b947292e29f0f947177b45f09aecfb5db9e5fec5ae8c484c9535cdb90dab8a91 ScriptablePlugin.h
ab2a44c5a707c2615e15c4cb1cca0511bbb54bce5d1ffc9f045a5578b1c1cc24 VPXPlugin.h
9a2f5cf25b193f0d9843d1943c8e7adf1554ca7a7383f1d1b8b9d888c9016856 MediaPlugin.h
"
here=$(cd "$(dirname "$0")" && pwd)

# Short and long forms of one commit name the same build.
same_commit() { case $1 in "$2"*) return 0 ;; esac; case $2 in "$1"*) return 0 ;; esac; return 1; }

# <sdk dir>: 0 if every header there is the pinned one.
matches() {
    local sum name
    while read -r sum name; do
        [ -n "$name" ] || continue
        echo "$sum  $1/$name" | sha256sum --check --status 2>/dev/null || return 1
    done <<< "$PINNED_HEADERS"
}

# <commit> <dest>: the headers at that commit, from GitHub. Prints the folder.
download() {
    local dir=$2/plugins/plugins sum name
    command -v curl >/dev/null || { echo "fetch-sdk: curl is needed to download VPX's plugin headers" >&2; return 1; }
    mkdir -p "$dir"
    while read -r sum name; do
        [ -n "$name" ] || continue
        curl -fsSL --retry 3 -o "$dir/$name.part" \
            "https://raw.githubusercontent.com/vpinball/vpinball/$1/plugins/plugins/$name" \
            || { rm -f "$dir/$name.part"; echo "fetch-sdk: can't download $name for VPX $1" >&2; return 1; }
        mv "$dir/$name.part" "$dir/$name"
    done <<< "$PINNED_HEADERS"
    (cd "$dir" && pwd)
}

case ${1:-} in
--print-pinned)
    echo "$PINNED_COMMIT"
    ;;
--list-known)
    grep -v '^$' <<< "$KNOWN_COMMITS"
    ;;
--known)
    rev=${2:?usage: fetch-sdk.sh --known <commit>}
    while read -r commit _; do
        [ -n "$commit" ] && same_commit "$rev" "$commit" && exit 0
    done <<< "$KNOWN_COMMITS"
    exit 1
    ;;
--matches)
    matches "${2:?usage: fetch-sdk.sh --matches <sdk dir>}"
    ;;
--pinned)
    dest=${2:-$here/sdk/$PINNED_COMMIT}
    if ! matches "$dest/plugins/plugins"; then
        download "$PINNED_COMMIT" "$dest" >/dev/null
        matches "$dest/plugins/plugins" \
            || { echo "fetch-sdk: the downloaded headers do not match VPX $PINNED_COMMIT's" >&2; exit 1; }
    fi
    (cd "$dest/plugins/plugins" && pwd)
    ;;
--for)
    rev=${2:?usage: fetch-sdk.sh --for <commit> [dest]}
    download "$rev" "${3:-$here/sdk/$rev}"
    ;;
--check-known)
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    bad=0
    while read -r commit build; do
        [ -n "$commit" ] || continue
        if download "$commit" "$work/$commit" >/dev/null && matches "$work/$commit/plugins/plugins"; then
            echo "ok: VPX $build ($commit) has the pinned plugin headers"
        else
            echo "FAIL: VPX $build ($commit) does not have the pinned plugin headers" >&2
            bad=1
        fi
    done <<< "$KNOWN_COMMITS"
    exit $bad
    ;;
-*)
    echo "fetch-sdk: unknown option $1" >&2
    exit 2
    ;;
*)
    src=${1:?usage: fetch-sdk.sh --pinned [dest] | --for <commit> [dest] | <vpinball checkout> <commit> [dest]}
    rev=${2:?usage: fetch-sdk.sh <vpinball checkout> <commit> [dest]}
    dest=${3:-$here/sdk/$rev}
    git -C "$src" cat-file -e "$rev^{commit}" 2>/dev/null \
        || { echo "fetch-sdk: $src has no commit $rev (git fetch there first)" >&2; exit 1; }
    mkdir -p "$dest"
    git -C "$src" archive "$rev" plugins/plugins | tar -x -C "$dest"
    (cd "$dest/plugins/plugins" && pwd)
    ;;
esac
