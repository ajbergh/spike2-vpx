#!/bin/bash
# fetch-sdk.sh <vpinball checkout> <commit> [dest] - the VPX plugin SDK headers
# (plugins/plugins) exactly as the VPX build you run was made with them.
#
#   ./fetch-sdk.sh ../../../vpinball 4fc7801e7
#
# The commit is the one in a release's folder name
# (VPinballX_BGFX-10.9.0-7175-4fc7801e7-...). The scriptable API is marked as
# unstable in its own header, so a plugin built against another commit's
# headers may load and then misbehave. Prints the SDK directory to give CMake
# as VPX_PLUGIN_SDK.
set -euo pipefail
src=${1:?usage: fetch-sdk.sh <vpinball checkout> <commit> [dest]}
rev=${2:?usage: fetch-sdk.sh <vpinball checkout> <commit> [dest]}
dest=${3:-$(dirname "$0")/sdk/$rev}
git -C "$src" cat-file -e "$rev^{commit}" 2>/dev/null \
    || { echo "fetch-sdk: $src has no commit $rev (git fetch there first)" >&2; exit 1; }
mkdir -p "$dest"
git -C "$src" archive "$rev" plugins/plugins | tar -x -C "$dest"
echo "$(cd "$dest/plugins/plugins" && pwd)"
