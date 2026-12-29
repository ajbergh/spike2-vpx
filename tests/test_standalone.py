import sys
import json
from io import BytesIO
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from spike2_vpx import readiness, standalone as st, vpmu, vpx


def test_vpmu_check_uses_only_stable_endpoint(monkeypatch):
    asset = dict(name=st.VPMU.filename, size=st.VPMU.size, digest="sha256:" + st.VPMU.sha256)
    doc = dict(tag_name=st.VPMU.release_tag, assets=[None, {}, asset])
    request = Mock(return_value=BytesIO(json.dumps(doc).encode()))
    monkeypatch.setattr(st.net, "urlopen", request)
    check = st.ReleaseCheck().refresh()
    assert request.call_count == 1
    assert request.call_args.args[0].full_url == "https://api.github.com/repos/VPMUnleashed/vpmu/releases/latest"
    assert check.asset.sha256 == st.VPMU.sha256 and check.fresh()
    assert "Latest VPMU" in check.summary()


@pytest.mark.parametrize("bad", [None, {}, {"version": "?", "checked_at": 100},
                                 {"version": "1.2.9", "checked_at": "now"},
                                 {"version": "1.2.9", "checked_at": 999999999999}])
def test_invalid_cached_release_ignored(bad):
    assert st.ReleaseCheck.cached({"vpmu_release_check": bad}) == st.ReleaseCheck()


def test_stale_release_survives_offline_and_invalid_metadata(monkeypatch):
    monkeypatch.setattr(st, "time", lambda: 100000)
    record = dict(version="1.2.10", checked_at=13600, sha256="bad")
    check = st.ReleaseCheck.cached({"vpmu_release_check": record})
    assert not check.fresh() and check.asset is None
    assert check.update_available(st.Plugin("VPMU", "1.2.9", None, True))
    assert not check.update_available(st.Plugin("VPMU", "dev", None, True))
    monkeypatch.setattr(st.net, "urlopen", Mock(side_effect=TimeoutError))
    failed = check.refresh()
    assert failed.checked_at == check.checked_at and "Last known VPMU 1.2.10" in failed.summary()
    assert "Offline" in st.ReleaseCheck().refresh().summary()
    monkeypatch.setattr(st.net, "urlopen", Mock(return_value=BytesIO(b'{"assets":[{"name":"bad"}]}')))
    assert "No verified release" in check.refresh().summary()


def test_startup_monitor_cache_manual_override_and_play_hint(monkeypatch, tmp_path):
    from spike2_vpx import standalone_ui as ui
    from spike2_vpx_setup import Setup
    monkeypatch.setattr(ui.vpmu_install, "LOCAL_SPIKE3_LOCK", False)
    app = Mock(busy=False, vpmu_player_ready=True)
    app.setup = Setup(tmp_path, log_to_file=False)
    app.setup.vpx_executable = lambda: tmp_path / st.EXE
    app.player.vpx_arguments.return_value = ""
    monkeypatch.setattr(ui.tk, "StringVar", Mock())
    monkeypatch.setattr(st, "plugins", lambda *_: {"vpmu": st.Plugin("VPMU", "1.0.0", tmp_path, True)})
    monkeypatch.setattr(st, "time", lambda: 100000)
    request = Mock(return_value=st.VPMU)
    monkeypatch.setattr(st, "latest_asset", request)
    monkeypatch.setattr(ui, "Thread", lambda target, daemon: Mock(start=target))
    monitor = ui.ReleaseMonitor(app)
    monitor.selected_player()
    monitor.poll()
    assert "available" in monitor.play_hint()
    assert app.setup.settings["vpmu_release_check"] == dict(version=st.VPMU.version, checked_at=100000)
    monkeypatch.setattr(st, "time", lambda: 186399)
    cached = ui.ReleaseMonitor(app)
    cached.selected_player()
    assert not cached.pending and cached.check.asset is None
    request.assert_called_once_with("VPMU")
    monkeypatch.setattr(st, "time", lambda: 186400)
    app.setup.settings["check_vpmu_updates"] = False
    ui.ReleaseMonitor(app).selected_player()
    assert request.call_count == 1
    app.setup.settings["check_vpmu_updates"] = True
    stale = ui.ReleaseMonitor(app)
    stale.selected_player()
    assert request.call_count == 2
    manual = st.ReleaseCheck("1.2.99", 186400)
    stale.accept(manual)
    stale.poll()
    assert stale.check == manual


def test_startup_automatic_refreshes_cached_version_and_rechecks_player(tmp_path, monkeypatch):
    from spike2_vpx import standalone_ui as ui
    from spike2_vpx_setup import Setup

    monkeypatch.setattr(ui.vpmu_install, "LOCAL_SPIKE3_LOCK", False)
    app = Mock(busy=False, vpmu_player_ready=True)
    app.setup = Setup(tmp_path, log_to_file=False)
    selected = tmp_path / st.EXE
    app.setup.vpx_executable = Mock(return_value=selected)
    app.root.grab_current.return_value = None
    app.player.vpx_arguments.return_value = ""
    policy = dict(player=str(selected), files={})
    app.setup.settings.update(vpmu_automatic=policy, vpmu_release_check=dict(version="1.2.7", checked_at=99999))
    app.setup.save()
    monkeypatch.setattr(ui.tk, "StringVar", Mock())
    monkeypatch.setattr(ui, "Thread", lambda target, daemon: Mock(start=target))
    monkeypatch.setattr(st, "time", lambda: 100000)
    monkeypatch.setattr(st, "latest_asset", Mock(return_value=st.VPMU))
    monkeypatch.setattr(st, "plugins", lambda *_: {})
    monkeypatch.setattr(ui.readiness, "inspect_profile", lambda *_: readiness.Profile())
    monitor = ui.ReleaseMonitor(app)
    monitor.selected_player()
    app.setup.vpx_executable.return_value = tmp_path / "other.exe"
    monitor.poll()
    app.start.assert_not_called()
    app.setup.vpx_executable.return_value = selected
    monitor = ui.ReleaseMonitor(app)
    monitor.selected_player()
    updated = dict(player=str(selected), files={"reviewed": "digest"})
    apply = Mock(return_value=updated)
    monkeypatch.setattr(ui.vpmu_install, "automatic_update", apply)
    app.start.side_effect = lambda work, done, *_: done(work())
    monitor.poll()
    assert apply.call_args.args[1] == selected
    assert app.setup.settings["vpmu_automatic"] == updated
    assert st.latest_asset.call_count == 2


def test_only_standalone_windows_x64_release_assets_with_hashes():
    names = [st.VPX.filename, st.VPX.filename.replace("standalone-", ""),
             st.VPX.filename.replace("x64", "x86"), st.VPX.filename.replace("Release", "Debug"),
             st.VPX.filename.replace("7267", "6000"), "Setup.exe"]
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


def test_verify_mixed_install_does_not_replace_files(tmp_path, monkeypatch):
    exe = tmp_path / "player" / st.EXE
    prefs = tmp_path / "profile"
    archive = tmp_path / "release.zip"
    with ZipFile(archive, "w") as package:
        for name in ("plugin.cfg", "plugin-vpmu64.dll", "vpmu64.dll", "libEGL.dll", "libGLESv2.dll"):
            package.writestr("release/plugins/vpmu/" + name, name)
        for name in ("spike2.vbs", "cgc.vbs"):
            package.writestr("release/scripts/" + name, name)
    monkeypatch.setattr(st, "fetch", lambda *_: archive)
    st.unpack(archive, prefs, plugin=True)
    def verify():
        return st.verify_vpmu(tmp_path, exe, ["-PrefPath", str(prefs)], st.VPMU, None)
    clean = verify()
    assert clean.differences() == []
    assert len(clean.files) == 7 and all(item.action == "Keep" for item in clean.files)
    st.unpack(archive, exe.parent, plugin=True)
    emulator = exe.parent / "plugins/vpmu/vpmu64.dll"
    emulator.write_bytes(b"older")
    (exe.parent / "plugins/vpmu/libEGL.dll").unlink()
    (exe.parent / "scripts/spike2.vbs").unlink()
    preview = verify()
    assert preview.summary() == "Add 1 · Replace 1 · Keep 5"
    issues = preview.differences()
    assert len(issues) == 3
    assert any("Two VPMU" in issue for issue in issues)
    assert any("Missing" in issue and "libEGL" in issue for issue in issues)
    assert any("Different" in issue and "vpmu64.dll" in issue for issue in issues)
    assert emulator.read_bytes() == b"older"
    assert not (exe.parent / "plugins/vpmu/libEGL.dll").exists()
    assert next(item for item in preview.files if item.path == emulator).installed_sha256 == st.payloads.file_sha256(emulator)
    (prefs / "scripts/spike2.vbs").unlink()
    missing = verify()
    assert missing.summary() == "Add 2 · Replace 1 · Keep 4"
    assert any(item.path == exe.parent / "scripts/spike2.vbs" and item.action == "Add" for item in missing.files)
    (exe.parent / "plugins/vpmu/libEGL.dll").mkdir()
    with pytest.raises(ValueError, match="path conflict"):
        verify()
    table = tmp_path / "game.vpx"
    override = tmp_path / "spike2.vbs"
    override.touch()
    assert st.system_script(exe, prefs, "spike2.vbs", table) == override


def test_roaming_plugin_and_script_fallback_and_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "user"))
    exe = tmp_path / st.EXE
    monkeypatch.setattr(vpx, "_is_amd64_pe", lambda _: True)
    monkeypatch.setattr(vpx, "vpx_file_version", lambda _: (10, 9, 0, 7321))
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
    args = ["-Ini", str(ini)]
    profile = readiness.inspect_profile(tmp_path, exe, args)
    assert not profile.issue("dpool_116")
    assert "cgc.vbs" in profile.issue("pulpf_102")
    (tmp_path / "cgc.vbs").touch()
    assert not profile.issue("pulpf_102", tmp_path / "table.vpx")
    assert vpmu.runtime(exe, args, "pulpf_102", tmp_path / "table.vpx") == ini
    ini.write_text("[Plugin.VPMU]\nEnable = 0\n")
    with pytest.raises(ValueError, match="Enable VPMU"):
        vpmu.runtime(exe, args)
    assert not readiness.inspect_profile(tmp_path, exe, args).problem
    private = st.profile(tmp_path, exe)
    assert ini.read_text() == "[Plugin.VPMU]\nEnable = 0\n"
    assert vpmu.runtime(exe, args, data=tmp_path) == private
    for disabled in ("Enable = 0", ""):
        private.write_text(f"[Plugin.VPMU]\n{disabled}\nPinMAMEPath = custom\n[Plugin.Nixie]\nEnable = 0\n")
        assert not readiness.inspect_profile(tmp_path, exe, ["-Ini", str(private)]).problem
        assert vpx.vpx_ini_get(["Enable", "PinMAMEPath"], section="Plugin.VPMU", path=private) == {
            "Enable": "1", "PinMAMEPath": "custom"}
        assert vpx.vpx_ini_get(["Enable"], section="Plugin.Nixie", path=private)["Enable"] == "0"
    with monkeypatch.context() as check:
        check.setattr(st, "save_profile", Mock(side_effect=AssertionError))
        assert not readiness.inspect_profile(tmp_path, exe, args).problem
    ini.write_text("[Plugin.VPMU]\nEnable = 1\n")
    make(exe.parent, "1.2.7")
    assert st.plugins(exe)["vpmu"].version == "1.2.7"
    (exe.parent / "plugins/vpmu/vpmu64.dll").unlink()
    with pytest.raises(ValueError, match="Missing"):
        vpmu.runtime(exe, ["-Ini", str(ini)])
    (exe.parent / "plugins/vpmu/plugin.cfg").write_text("broken")
    assert "vpmu" not in st.plugins(exe)


def test_vpmu_stable_release_and_installed_status(tmp_path):
    asset = dict(name=st.VPMU.filename, size=st.VPMU.size, digest="sha256:" + st.VPMU.sha256)
    release = dict(tag_name=st.VPMU.release_tag, assets=[asset])
    assert st.releases("VPMU", [release])[0].version == st.VPMU.version
    assert not st.releases("VPMU", [dict(release, prerelease=True), dict(release, tag_name="v9.0.0")])
    def status(version, checked=True):
        return st.plugin_status(st.Plugin("VPMU", version, tmp_path, True), st.VPMU, checked)
    assert "pinned" in status(st.VPMU.version, False)
    assert "Up to date" in status(st.VPMU.version)
    assert "Update available" in status("1.2.7")
    assert "Newer" in status("10.0.0")
    assert "unknown" in status("?")
    assert "missing" in st.plugin_status(None, st.VPMU, True)


def test_profile_preserves_original_ini_and_uses_selected_player(tmp_path):
    exe = tmp_path / "player" / st.EXE
    source = tmp_path / "desktop.ini"
    original = "[Player]\nPlayfieldWidth = 600\n[Plugin.Nixie]\nEnable = 1\n[ScoreView]\nScoreViewOutput = 2\n"
    source.write_text(original)
    data = tmp_path / "data"
    private = st.save_profile(data, exe, source, {"Plugin.Nixie": {"Enable": "0"},
                                                 "ScoreView": {"ScoreViewOutput": 1, "ScoreViewWidth": 192}})
    assert source.read_text() == original
    assert vpx.vpx_ini_get(["Enable"], section="Plugin.Nixie", path=private)["Enable"] == "0"
    assert vpx.vpx_ini_get(["PlayfieldWidth"], path=private)["PlayfieldWidth"] == "600"
    assert st.source_ini(data, exe) == private
    assert st.profile(data, tmp_path / "other" / st.EXE) != private
    if sys.platform == "win32":
        args = vpx.split_vpx_arguments(st.arguments(data, exe, '-Ini "my ini.ini" -LessCPUthreads'))
        assert args == ["-LessCPUthreads", "-Ini", str(private)]
        exe.parent.mkdir()
        (exe.parent / st.MARKER).touch()
        managed = vpx.split_vpx_arguments(st.arguments(data, exe, ""))
        assert vpx.cli_pref_path(exe, managed) == data / "standalone/preferences"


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
    monkeypatch.setattr(vpx, "native_player_supported", lambda _: True)
    def reject(*args):
        raise ValueError("checksum mismatch")
    monkeypatch.setattr(st, "fetch", reject)
    with pytest.raises(ValueError, match="checksum"):
        st.prepare(tmp_path, exe, st.VPMU, lambda msg: None)
    assert not st.builds(tmp_path)
    assert exe.read_bytes() == b"original"


def test_startup_automatic_update_is_blocked_for_spike3_build(tmp_path, monkeypatch):
    from spike2_vpx import standalone_ui as ui
    from spike2_vpx_setup import Setup

    app = Mock(busy=False, vpmu_player_ready=True)
    app.setup = Setup(tmp_path, log_to_file=False)
    selected = tmp_path / st.EXE
    app.setup.vpx_executable = Mock(return_value=selected)
    app.root.grab_current.return_value = None
    app.player.vpx_arguments.return_value = ""
    policy = dict(player=str(selected), files={})
    app.setup.settings.update(vpmu_automatic=policy, vpmu_release_check=dict(version="1.2.7", checked_at=99999))
    app.setup.save()
    monkeypatch.setattr(ui.tk, "StringVar", Mock())
    monkeypatch.setattr(ui, "Thread", lambda target, daemon: Mock(start=target))
    monkeypatch.setattr(st, "time", lambda: 100000)
    monkeypatch.setattr(st, "latest_asset", Mock(return_value=st.VPMU))
    monkeypatch.setattr(st, "plugins", lambda *_: {"vpmu": st.Plugin("VPMU", "1.4.5", tmp_path, True)})
    monkeypatch.setattr(ui.readiness, "inspect_profile", lambda *_: readiness.Profile())
    apply = Mock()
    monkeypatch.setattr(ui.vpmu_install, "automatic_update", apply)
    monitor = ui.ReleaseMonitor(app)
    monitor.selected_player()
    monitor.poll()
    apply.assert_not_called()
    app.start.assert_not_called()
    assert "disabled" in monitor.play_hint()
