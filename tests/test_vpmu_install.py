"""Only synthetic players and ZIPs under pytest's temporary directory."""

from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
import json
import sys
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from spike2_vpx import standalone as st, vpmu_install as install, vpx


@pytest.fixture
def player(tmp_path, monkeypatch):
    exe = tmp_path / "player" / st.EXE
    exe.parent.mkdir()
    exe.write_bytes(b"player")
    args = ["-PrefPath", str(tmp_path / "profile")]
    archive = tmp_path / "standalone/downloads" / st.VPMU.filename
    archive.parent.mkdir(parents=True)
    with ZipFile(archive, "w") as package:
        for name in (*st.PLUGIN_FILES, *st.SYSTEM_SCRIPTS, st.ANGLE_NOTICE):
            content = name
            if name == "plugin.cfg":
                content = (f'[configuration]\nid="VPMU"\nversion="{st.VPMU.version}"\n'
                           '[libraries]\nwindows.x64="plugin-vpmu64.dll"')
            package.writestr("release/" + st.release_path(name).as_posix(), content)
    asset = replace(st.VPMU, size=archive.stat().st_size, sha256=sha256(archive.read_bytes()).hexdigest())
    monkeypatch.setattr(install, "LOCAL_SPIKE3_LOCK", False)
    monkeypatch.setattr(install, "closed_player", lambda _: nullcontext())
    monkeypatch.setattr(st.payloads, "download", Mock(side_effect=AssertionError("unexpected download")))
    return tmp_path, exe, args, asset


def apply(player):
    preview = st.verify_vpmu(*player, Mock())
    return install.apply(*player, preview, Mock())


def restore(player):
    context = player[:3]
    install.restore(*context, install.restore_preview(*context))


def test_automatic_requires_fresh_release_exact_player_and_unchanged_files(player, monkeypatch):
    data, exe, args, asset = player
    monkeypatch.setattr(vpx, "native_player_supported", lambda p: p == exe)
    policy = install.authorize(*player, Mock())
    assert not install.automatic_policy({"vpmu_automatic": policy}, exe.with_name("other.exe"))
    check = st.ReleaseCheck(asset.version, int(st.time()), asset=asset)
    for stale in (replace(check, checked_at=0), replace(check, asset=None), replace(check, error="offline")):
        with pytest.raises(ValueError, match="fresh"):
            install.automatic_update(data, exe, args, stale, policy, Mock())
    assert not (exe.parent / "plugins").exists()
    policy = install.automatic_update(data, exe, args, check, policy, Mock())
    assert install.automatic_update(data, exe, args, check, policy, Mock()) == policy
    script = exe.parent / "scripts/spike2.vbs"
    script.write_bytes(b"custom")
    with pytest.raises(ValueError, match="changed"):
        install.automatic_update(data, exe, args, check, policy, Mock())
    with pytest.raises(ValueError, match="repair"):
        install.authorize(*player, Mock())
    assert script.read_bytes() == b"custom"


def test_automatic_excludes_shared_and_unsupported_players(player, monkeypatch):
    data, exe, _, _ = player
    monkeypatch.setattr(vpx, "native_player_supported", lambda _: False)
    with pytest.raises(ValueError, match="10.9"):
        install.authorize(*player, Mock())
    monkeypatch.setattr(vpx, "native_player_supported", lambda _: True)
    cfg = data / "profile/plugins/vpmu/plugin.cfg"
    cfg.parent.mkdir(parents=True)
    cfg.touch()
    with pytest.raises(ValueError, match="single player-local"):
        install.authorize(*player, Mock())


@pytest.mark.parametrize("profile", [False, True])
def test_update_and_offline_restore(player, profile):
    data, exe, _, asset = player
    root = data / "profile" if profile else exe.parent
    plugin = root / "plugins/vpmu"
    plugin.mkdir(parents=True)
    (plugin / "plugin.cfg").write_bytes(b"broken")
    (plugin / "vpmu64.dll").write_bytes(b"old")
    (plugin / "custom.ini").write_bytes(b"settings")
    ini = exe.parent / "VPinballX.ini"
    ini.write_bytes(b"original")
    marker = exe.parent / st.MARKER
    marker.write_bytes(b'{"vpx":"mine", "vpmu":"old"}')
    saved = marker.read_bytes()
    backup = apply(player)
    assert (backup / "vpmu64.dll").read_bytes() == b"old"
    assert not st.verify_vpmu(*player, Mock()).differences()
    assert (root / "scripts/spike2.vbs").is_file()
    assert (plugin / st.ANGLE_NOTICE).is_file()
    assert json.loads(marker.read_text()) == dict(vpx="mine", vpmu=asset.version, vpmu_sha256=asset.sha256)
    (data / "standalone/downloads" / asset.filename).unlink()
    restore(player)
    assert marker.read_bytes() == saved and ini.read_bytes() == b"original"
    assert (plugin / "plugin.cfg").read_bytes() == b"broken"
    assert (plugin / "custom.ini").read_bytes() == b"settings"
    assert (plugin / "vpmu64.dll").read_bytes() == b"old"
    assert not (root / "scripts/spike2.vbs").exists()
    with pytest.raises(ValueError, match="No VPMU backup"):
        restore(player)


def test_install_refuses_stale_preview_and_changed_restore(player):
    _, exe, _, _ = player
    preview = st.verify_vpmu(*player, Mock())
    script = exe.parent / "scripts/spike2.vbs"
    script.parent.mkdir()
    script.write_bytes(b"custom")
    with pytest.raises(ValueError, match="changed after preview"):
        install.apply(*player, preview, Mock())
    assert script.read_bytes() == b"custom"
    backup = apply(player)
    (backup / script.name).write_bytes(b"bad")
    with pytest.raises(ValueError, match="checksum failed"):
        restore(player)
    assert not st.verify_vpmu(*player, Mock()).differences()
    script.write_bytes(b"new user changes")
    with pytest.raises(ValueError, match="changed since"):
        restore(player)
    assert script.read_bytes() == b"new user changes"


def test_failed_write_rolls_back_every_published_file(player, monkeypatch):
    _, exe, _, _ = player
    plugin = exe.parent / "plugins/vpmu"
    plugin.mkdir(parents=True)
    (plugin / "plugin.cfg").write_bytes(b"earlier")
    write = install.support.atomic_write
    def fail(path, content):
        if path.name == "libGLESv2.dll":
            raise PermissionError("locked")
        write(path, content)
    monkeypatch.setattr(install.support, "atomic_write", fail)
    with pytest.raises(RuntimeError, match="Previous files restored"):
        apply(player)
    assert (plugin / "plugin.cfg").read_bytes() == b"earlier"
    assert list(plugin.iterdir()) == [plugin / "plugin.cfg"]


def test_failed_verification_reverts_to_previous_files(player, monkeypatch):
    _, exe, _, _ = player
    preview = st.verify_vpmu(*player, Mock())
    digest = install._digest
    def progress(message):
        if message.startswith("Verifying installed"):
            def fail_once(path):
                monkeypatch.setattr(install, "_digest", digest)
                return "mismatch"
            monkeypatch.setattr(install, "_digest", fail_once)
    with pytest.raises(RuntimeError, match="Previous files restored.*checksums"):
        install.apply(*player, preview, progress)
    assert not (exe.parent / "plugins/vpmu/plugin.cfg").exists()
    assert st.verify_vpmu(*player, Mock()) == preview


def test_interrupted_restore_can_resume(player, monkeypatch):
    data, exe, _, _ = player
    plugin = exe.parent / "plugins/vpmu"
    plugin.mkdir(parents=True)
    (plugin / "plugin.cfg").write_bytes(b"old")
    apply(player)
    write = install.support.atomic_write
    def interrupt(path, content):
        if path.name == "plugin.cfg":
            raise PermissionError("locked")
        write(path, content)
    with monkeypatch.context() as context:
        context.setattr(install.support, "atomic_write", interrupt)
        with pytest.raises(PermissionError):
            restore(player)
    with pytest.raises(ValueError, match="Restore VPMU"):
        install.require_complete(data, exe)
    restore(player)
    install.require_complete(data, exe)
    assert (plugin / "plugin.cfg").read_bytes() == b"old"


def test_interruption_can_be_recovered_without_download(player, monkeypatch):
    _, exe, _, _ = player
    write = install.support.atomic_write
    def interrupt(path, content):
        if path.name == "vpmu64.dll":
            raise KeyboardInterrupt()
        write(path, content)
    monkeypatch.setattr(install.support, "atomic_write", interrupt)
    with pytest.raises(KeyboardInterrupt):
        apply(player)
    assert (exe.parent / "plugins/vpmu/plugin.cfg").exists()
    with pytest.raises(ValueError, match="interrupted"):
        apply(player)
    restore(player)
    assert not (exe.parent / "plugins/vpmu/plugin.cfg").exists()


def test_reject_changed_backup_destination(player):
    data, exe, _, _ = player
    backup = apply(player)
    journal = backup.parent / "latest.json"
    record = json.loads(journal.read_text())
    other = data / "outside.dll"
    other.write_bytes((exe.parent / "plugins/vpmu/plugin.cfg").read_bytes())
    record["files"][0]["path"] = str(other)
    journal.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="same VPX player"):
        restore(player)
    assert other.is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive file handle")
@pytest.mark.parametrize("output", [b'"VPinballX_BGFX64.exe","1234"', b''])
def test_player_guard_fails_closed(tmp_path, monkeypatch, output):
    exe = tmp_path / st.EXE
    exe.touch()
    monkeypatch.setattr(vpx, "native_player_supported", lambda _: True)
    monkeypatch.setattr(install.subprocess, "run", Mock(return_value=Mock(returncode=0, stdout=output)))
    with pytest.raises(ValueError, match="Close all|confirm"):
        with install.closed_player(exe):
            pytest.fail("unexpected update")
    exe.write_bytes(b"handle released")


def test_new_runtime_files_are_installed_journaled_and_restored(player):
    data, exe, _, asset = player
    plugin = exe.parent / "plugins/vpmu"
    nested = plugin / "mpf/vpmu_fast_link/__init__.py"
    nested.parent.mkdir(parents=True)
    nested.write_bytes(b"old init")
    helper = plugin / "spooky_host.exe"
    helper.write_bytes(b"old host")
    backup = apply(player)
    assert (backup / "mpf/vpmu_fast_link/__init__.py").read_bytes() == b"old init"
    assert (backup / "spooky_host.exe").read_bytes() == b"old host"
    assert nested.read_bytes() == b"mpf/vpmu_fast_link/__init__.py"
    assert helper.read_bytes() == b"spooky_host.exe"
    record = json.loads((backup.parent / "latest.json").read_text())
    assert str(nested) in {row["path"] for row in record["files"]}
    assert str(helper) in {row["path"] for row in record["files"]}
    restore(player)
    assert nested.read_bytes() == b"old init"
    assert helper.read_bytes() == b"old host"
    assert not (plugin / "mpf/vpmu_mpf.py").exists()
    assert not (plugin / "vpmu_fast_gd.dll").exists()


def test_spike3_build_refuses_to_replace_the_local_vpmu_plugin(monkeypatch):
    assert install.LOCAL_SPIKE3_LOCK
    calls = (
        lambda: install.apply(None, None, None, None, None, None),
        lambda: install.restore(None, None, None, None),
        lambda: install.restore_preview(None, None, None),
        lambda: install.automatic_preview(None, None, None, None, None),
        lambda: install.authorize(None, None, None, None, None),
        lambda: install.automatic_update(None, None, None, None, None, None),
    )
    for call in calls:
        with pytest.raises(ValueError, match="locally built VPMU plugin"):
            call()
    monkeypatch.setattr(install, "LOCAL_SPIKE3_LOCK", True)


def test_spike3_lock_allows_recovering_only_a_pending_backup(player, monkeypatch):
    data, exe, args, _ = player
    plugin = exe.parent / "plugins/vpmu"
    plugin.mkdir(parents=True)
    (plugin / "plugin.cfg").write_bytes(b"broken")
    backup = apply(player)
    assert backup is not None
    monkeypatch.setattr(install, "LOCAL_SPIKE3_LOCK", True)
    with pytest.raises(ValueError, match="locally built VPMU plugin"):
        install.restore_preview(data, exe, args)
    journal = backup.parent / "latest.json"
    record = json.loads(journal.read_text())
    record["state"] = "pending"
    journal.write_text(json.dumps(record))
    assert install.has_pending_backup(data, exe)
    preview = install.restore_preview(data, exe, args)
    install.restore(data, exe, args, preview)
    assert (plugin / "plugin.cfg").read_bytes() == b"broken"
    assert not install.has_pending_backup(data, exe)
