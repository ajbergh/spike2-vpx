import sys
from zipfile import ZipFile

import pytest

from spike2_vpx import standalone as st, vpmu
from spike2_vpx_setup import vpxsetup
import padvpx
import play_spike2


def test_only_standalone_windows_x64_release_assets_with_hashes():
    names = [st.VPX.filename, st.VPX.filename.replace("VPinballX-", "VPinballX-Legacy_BGFX-"),
             st.VPX.filename.replace("x64", "x86"), st.VPX.filename.replace("Release", "Debug"),
             st.VPX.filename.replace("7328", "6000"), "Setup.exe"]
    assets = [dict(name=name, size=st.VPX.size, digest="sha256:" + st.VPX.sha256) for name in names]
    assets.append(dict(name=names[0], size=99, digest=None))
    data = [dict(tag_name=st.VPX.release_tag, assets=assets)]
    assert [p.filename for p in st.releases("VPX", data)] == [st.VPX.filename]
    assert not st.releases("VPMU", data)
    data[0]["draft"] = True
    assert not st.releases("VPX", data)


@pytest.mark.parametrize("bad", ["../bad", "foo/../bad", "C:/temp/bad", "/bad", "..\\bad", "file:stream"])
def test_member_boundaries(tmp_path, bad):
    path = tmp_path / "download.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr(bad, b"bad")
    with pytest.raises(ValueError):
        st.unpack(path, tmp_path / "stage")


def test_plugin_subset(tmp_path):
    path = tmp_path / "download.zip"
    with ZipFile(path, "w") as archive:
        for name in ("VPMU.exe", "scripts/cgc.vbs", "scripts/spike2.vbs", "plugins/vpmu/plugin.cfg",
                     "source/vpx-plugin/plugin.cfg", "other.cmd"):
            archive.writestr("release/" + name, b"content")
    stage = tmp_path / "stage"
    st.unpack(path, stage, True)
    assert {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()} == {
        "plugins/vpmu/plugin.cfg", "scripts/spike2.vbs", "scripts/cgc.vbs"}


def test_roaming_plugin_and_script_fallback_and_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "user"))
    exe = tmp_path / st.EXE
    monkeypatch.setattr(vpxsetup, "vpx_file_version", lambda _: (10, 9, 0, 7321))
    prefs = st.preferences(exe)
    def make(where, version):
        folder = where / "plugins/vpmu"
        folder.mkdir(parents=True)
        (folder / "plugin.cfg").write_text(f'[configuration]\nid="VPMU"\nversion="{version}"\n'
                                            '[libraries]\nwindows.x64="plugin-vpmu64.dll"')
        for file in ["plugin-vpmu64.dll", "vpmu64.dll", "libEGL.dll", "libGLESv2.dll"]:
            (folder / file).touch()
    make(prefs, "1.2.3")
    (prefs / "scripts").mkdir()
    (prefs / "scripts/spike2.vbs").touch()
    ini = tmp_path / "small.ini"
    ini.write_text("[Plugin.VPMU]\nEnable = 1\n")
    assert st.plugins(exe)["vpmu"].version == "1.2.3"
    assert st.plugins(exe)["vpmu"].available
    assert vpmu.runtime(exe, ["-Ini", str(ini)]) == ini
    make(exe.parent, "1.2.7")
    assert st.plugins(exe)["vpmu"].version == "1.2.7"
    (exe.parent / "plugins/vpmu/vpmu64.dll").unlink()
    with pytest.raises(ValueError, match="Missing"):
        vpmu.runtime(exe, ["-Ini", str(ini)])


def test_profile_preserves_original_ini_and_uses_selected_player(tmp_path):
    exe = tmp_path / "player" / st.EXE
    source = tmp_path / "desktop.ini"
    original = "[Player]\nPlayfieldWidth = 600\n[Plugin.Nixie]\nEnable = 1\n[ScoreView]\nScoreViewOutput = 2\n"
    source.write_text(original)
    data = tmp_path / "data"
    private = st.save_profile(data, exe, source, {"Plugin.Nixie": {"Enable": "0"},
                                                 "ScoreView": {"ScoreViewOutput": 1, "ScoreViewWidth": 192}})
    assert source.read_text() == original
    assert padvpx.vpx_ini_get(["Enable"], section="Plugin.Nixie", path=private)["Enable"] == "0"
    assert padvpx.vpx_ini_get(["PlayfieldWidth"], path=private)["PlayfieldWidth"] == "600"
    assert st.source_ini(data, exe) == private
    assert st.profile(data, tmp_path / "other" / st.EXE) != private
    if sys.platform == "win32":
        args = play_spike2.split_vpx_arguments(st.arguments(data, exe, '-Ini "my ini.ini" -LessCPUthreads'))
        assert args == ["-LessCPUthreads", "-Ini", str(private)]
        exe.parent.mkdir()
        (exe.parent / st.MARKER).touch()
        managed = play_spike2.split_vpx_arguments(st.arguments(data, exe, ""))
        assert play_spike2._cli_pref_path(exe, managed) == data / "standalone/preferences"


def test_layout_priority(tmp_path):
    table = tmp_path / "game.vpx"
    folder = tmp_path / (tmp_path.name + ".nix")
    assert st.layout(table, "default") == "default"
    folder.touch()
    assert st.layout(table) == str(folder)
    table.with_suffix(".nix").touch()
    assert st.layout(table) == str(table.with_suffix(".nix"))


def test_failed_player_copy_never_changes_original(tmp_path, monkeypatch):
    exe = tmp_path / "source" / st.EXE
    exe.parent.mkdir()
    exe.write_bytes(b"original")
    monkeypatch.setattr(vpxsetup, "native_player_supported", lambda _: True)
    def reject(*args):
        raise ValueError("checksum mismatch")
    monkeypatch.setattr(st, "fetch", reject)
    with pytest.raises(ValueError, match="checksum"):
        st.prepare(tmp_path, exe, st.VPMU, lambda msg: None)
    assert not st.builds(tmp_path)
    assert exe.read_bytes() == b"original"
