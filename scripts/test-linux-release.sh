#!/bin/bash
# test-linux-release.sh <archive> - smoke test a Linux release archive, the
# counterpart of installer/Test-NativeInstaller.ps1.
#
#   scripts/test-linux-release.sh dist/SPIKE2-VPX-0.8.2-Linux-x64.tar.gz
#
# Checks the checksum and contents, that the prebuilt plugin exports its entry
# points and finds every library it needs, then installs it with the
# archive's own install.sh into a stand-in VPX folder and ini, with no network
# and no compiler needed. Finally runs the Linux tests from the unpacked tree,
# so a file left out of the archive fails here. Touches nothing outside a
# temporary folder.
set -euo pipefail
archive=$(cd "$(dirname "${1:?usage: test-linux-release.sh <archive>}")" && pwd)/$(basename "$1")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fail() { echo "test-linux-release: FAIL: $*" >&2; exit 1; }
ok() { echo "ok: $*"; }

(cd "$(dirname "$archive")" && sha256sum --check --strict "$(basename "$archive").sha256" >/dev/null) \
    || fail "checksum does not match"
ok "checksum"

tar -xzf "$archive" -C "$work"
tops=("$work"/*)
[ ${#tops[@]} = 1 ] && [ -d "${tops[0]}" ] || fail "the archive must hold one top folder"
tree=${tops[0]}
version=$(cat "$tree/VERSION")
[ "$(basename "$tree")" = "spike2-vpx-$version" ] || fail "top folder $(basename "$tree") does not match VERSION $version"
[ "$(basename "$archive")" = "SPIKE2-VPX-$version-Linux-x64.tar.gz" ] || fail "archive name does not match VERSION $version"

plugin=$tree/plugins/spike2
pinned=$("$plugin/fetch-sdk.sh" --print-pinned)
so=$plugin/prebuilt/$pinned/spike2/plugin-spike2.so
for f in "$so" "$plugin/prebuilt/$pinned/spike2/plugin.cfg" "$plugin/install.sh" \
         "$tree/tools/spike2_emu/watch.sh" "$tree/tools/spike2_emu/vpx/padsidecar.py" \
         "$tree/tools/spike2_emu/linux-engine/s2v-engine" "$tree/Docs/Linux.md" \
         "$tree/LICENSE" "$tree/LEGAL.md"; do
    [ -e "$f" ] || fail "missing ${f#$work/}"
done
[ -x "$tree/tools/spike2_emu/linux-engine/s2v-engine" ] || fail "s2v-engine lost its execute bit"
ok "contents (version $version, plugin for VPX $pinned)"

for sym in Spike2PluginLoad Spike2PluginUnload; do
    nm -D --defined-only "$so" | grep -qw "$sym" || fail "plugin does not export $sym"
done
missing=$(ldd "$so" | grep 'not found' || true)
[ -z "$missing" ] || fail "plugin needs libraries this system lacks: $missing"
ok "plugin exports and libraries ($(ldd "$so" | grep -o 'libstdc++[^ ]*' | head -1))"

# A stand-in for VPX: install.sh only needs the executable and the folder name.
vpx=$work/VPX/VPinballX_BGFX-10.9.0-7175-$pinned-linux-x64-Release
mkdir -p "$vpx/plugins"
printf '#!/bin/sh\n' > "$vpx/VPinballX_BGFX"
chmod +x "$vpx/VPinballX_BGFX"
ini=$work/VPinballX.ini
printf '[Player]\nBGSet = 0\n' > "$ini"
log=$work/install.log
# No cmake or compiler on PATH: the prebuilt plugin must be used as it is.
bin=$work/bin
mkdir -p "$bin"
for t in bash sh sed python3 dirname basename cat rm ln mkdir cp; do
    ln -s "$(command -v "$t")" "$bin/$t"
done
VPX_INI=$ini PATH=$bin bash "$plugin/install.sh" "$vpx" > "$log" 2>&1 \
    || { cat "$log" >&2; fail "install.sh failed"; }
grep -q "using the prebuilt plugin" "$log" || { cat "$log" >&2; fail "install.sh did not use the prebuilt plugin"; }
[ "$(readlink "$vpx/plugins/spike2")" = "$plugin/prebuilt/$pinned/spike2" ] || fail "plugins/spike2 does not point at the prebuilt plugin"
grep -qx 'Enable = 1' "$ini" && grep -qx '\[Plugin.Spike2\]' "$ini" || fail "the ini does not enable the plugin"
cmp -s "$ini.before-spike2" <(printf '[Player]\nBGSet = 0\n') || fail "the ini's backup is not the original"
VPX_INI=$ini PATH=$bin bash "$plugin/install.sh" "$vpx" > "$log" 2>&1 || fail "a second install.sh failed"
grep -q "already enabled" "$log" || fail "a second install.sh changed the ini again"
ok "install.sh with the prebuilt plugin (twice)"

# Another VPX build fetch-sdk.sh knows to have the same plugin headers.
known=$("$plugin/fetch-sdk.sh" --list-known | awk -v p="$pinned" '$1 != p {print $2 " " $1; exit}')
if [ -n "$known" ]; then
    newer=$work/VPX/VPinballX_BGFX-${known% *}-${known#* }-linux-x64-Release
    mkdir -p "$newer/plugins"
    cp "$vpx/VPinballX_BGFX" "$newer/"
    VPX_INI=$ini PATH=$bin bash "$plugin/install.sh" "$newer" > "$log" 2>&1 \
        || { cat "$log" >&2; fail "install.sh failed for VPX ${known% *}"; }
    [ "$(readlink "$newer/plugins/spike2")" = "$plugin/prebuilt/$pinned/spike2" ] \
        || { cat "$log" >&2; fail "VPX ${known% *} did not get the prebuilt plugin"; }
    ok "install.sh with the prebuilt plugin for VPX ${known% *}, offline"
fi

other=$work/VPX/VPinballX_BGFX-10.9.0-7000-0123456789-linux-x64-Release
mkdir -p "$other/plugins"
cp "$vpx/VPinballX_BGFX" "$other/"
if VPX_INI=$ini PATH=$bin bash "$plugin/install.sh" "$other" > "$log" 2>&1; then
    fail "install.sh installed a plugin for an unknown VPX build without its headers"
fi
grep -q "give a vpinball checkout" "$log" || { cat "$log" >&2; fail "install.sh did not explain what an unknown VPX build needs"; }
[ ! -e "$other/plugins/spike2" ] || fail "install.sh left a plugin in an unknown VPX build"
ok "install.sh stops for an unknown VPX build it can't get headers for (offline)"

(cd "$tree" && python3 -m unittest -q tests.test_cfbwrite tests.test_linux_engine \
    tests.test_padsidecar_linux tests.test_padvpx_prepare tests.test_dof_linux \
    tests.test_sbin_path_linux) || fail "the Linux tests failed in the unpacked tree"
ok "Linux tests in the unpacked tree"
echo "test-linux-release: $(basename "$archive") passed"
