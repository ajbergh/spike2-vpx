#!/bin/bash
# build-linux-release.sh [version] [output folder] - the Linux release archive.
#
#   scripts/build-linux-release.sh              # VERSION, into dist/
#   scripts/build-linux-release.sh 0.9.0-beta2 dist
#
# Makes SPIKE2-VPX-<version>-Linux-x64.tar.gz and its .sha256, the Linux
# counterpart of the Windows installer:
#
#   spike2-vpx-<version>/                      the committed tree (git archive HEAD)
#   spike2-vpx-<version>/plugins/spike2/prebuilt/<commit>/spike2/
#       plugin-spike2.so, plugin.cfg           the VPX plugin, built for the VPX
#                                              build fetch-sdk.sh --pinned names
#
# The rig's own binaries are not in it: they are built on the player's machine
# on the first run (ensurebuild.sh), because the guest libraries link against
# the libc of the player's own card image.
#
# Built from the commit, not the working copy, so the archive and its plugin
# are always the same sources. Needs git, cmake, g++ and curl. Prints the
# archive's path.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
version=${1:-$(tr -d '[:space:]' < "$root/VERSION")}
out=${2:-$root/dist}
if ! [[ $version =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta([1-9][0-9]*)?)?$ ]]; then
    echo "build-linux-release: version '$version' is not MAJOR.MINOR.PATCH, MAJOR.MINOR.PATCH-beta or MAJOR.MINOR.PATCH-betaN" >&2
    exit 1
fi
if [ -n "$(git -C "$root" status --porcelain --untracked-files=no)" ]; then
    echo "build-linux-release: uncommitted changes are not in the archive (it is built from HEAD)" >&2
fi

name=SPIKE2-VPX-$version-Linux-x64
top=spike2-vpx-$version
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

git -C "$root" archive --format=tar --prefix="$top/" HEAD | tar -x -C "$work"
tree=$work/$top
printf '%s\n' "$version" > "$tree/VERSION"

plugin=$tree/plugins/spike2
pinned=$("$plugin/fetch-sdk.sh" --print-pinned)
sdk=$("$plugin/fetch-sdk.sh" --pinned "$work/sdk")
cmake -S "$plugin" -B "$work/build" -DCMAKE_BUILD_TYPE=Release -DVPX_PLUGIN_SDK="$sdk" >/dev/null
cmake --build "$work/build" --parallel >&2
strip --strip-unneeded "$work/build/spike2/plugin-spike2.so"
mkdir -p "$plugin/prebuilt/$pinned"
cp -R "$work/build/spike2" "$plugin/prebuilt/$pinned/spike2"

mkdir -p "$out"
out=$(cd "$out" && pwd)
archive=$out/$name.tar.gz
# The same bytes from the same commit: sorted, owner-less, dated by the commit.
mtime=$(git -C "$root" log -1 --format=%ct HEAD)
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$mtime" \
    -C "$work" -cf - "$top" | gzip -9n > "$archive"
(cd "$out" && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
echo "$archive"
