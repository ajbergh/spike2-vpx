import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from spike2_vpx import standalone as st, support
from spike2_vpx_setup import Setup


def release(tag=st.VPX.release_tag, filename=st.VPX.filename):
    url = f"https://github.com/vpinball/vpinball/releases/download/{tag}/{filename}"
    return dict(tag_name=tag, prerelease=True,
                body="**Use the BGFX 64bit standalone build on Windows**, its the preferred setup there now: " + url,
                assets=[dict(name=filename, browser_download_url=url, size=st.VPX.size, digest="sha256:" + st.VPX.sha256)])


def test_preferred_uses_link_in_release_body_each_time(monkeypatch, tmp_path):
    beta = release()
    old = release("v10.9.0-7267-6a54969e2", "VPinballX_BGFX-10.9.0-7267-6a54969e2-windows-standalone-x64-Release.zip")
    assert st.preferred([old]).version == "10.9.0.7267"
    new = release("v10.9.0-7400-abcd12345", "VPinballX-10.9.0-7400-abcd12345-windows-x64-Release.zip")
    beta["assets"].extend(new["assets"])
    feeds = iter([[dict(new, draft=True), beta, old], [new, beta]])
    monkeypatch.setattr(st, "release_feed", lambda key: next(feeds))
    monkeypatch.setattr(st, "prepare", lambda data, player, plugin, progress, screen: player.version)
    assert st.prepare_preferred(tmp_path, print, (800, 600)) == "10.9.0.7328"
    assert st.prepare_preferred(tmp_path, print, (800, 600)) == "10.9.0.7400"


@pytest.mark.parametrize("change", ["missing", "foreign", "ambiguous", "legacy", "digest", "other_tag"])
def test_no_guessing_or_silent_downgrade(change):
    doc = release()
    if change == "missing":
        doc["body"] = ""
    if change == "foreign":
        doc["body"] = doc["body"].replace("github.com", "github.com.example.org")
    if change == "ambiguous":
        doc["body"] += "\n" + doc["body"]
    if change == "legacy":
        doc = release(filename=st.VPX.filename.replace("VPinballX-", "VPinballX-Legacy_GL-"))
    if change == "digest":
        doc["assets"][0]["digest"] = None
    if change == "other_tag":
        doc["tag_name"] = "v10.9.0-7311-aabbcc"
    with pytest.raises(ValueError):
        st.preferred([doc, release()])


def test_existing_download_needs_exact_hash(tmp_path, monkeypatch):
    from dataclasses import replace
    from hashlib import sha256
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    local = tmp_path / "Downloads" / st.VPX.filename
    local.parent.mkdir()
    asset = replace(st.VPX, size=3, sha256=sha256(b"zip").hexdigest())
    local.write_bytes(b"bad")
    def stop(*args, **kwargs):
        raise ValueError("download requested")
    monkeypatch.setattr(st.payloads, "download", stop)
    with pytest.raises(ValueError, match="download requested"):
        st.fetch(tmp_path, asset, print)
    local.write_bytes(b"zip")
    assert st.fetch(tmp_path, asset, print).read_bytes() == b"zip"
    assert local.read_bytes() == b"zip"


@pytest.mark.parametrize("size", [(3840, 2160), (768, 1366), (800, 600)])
def test_wizard_desktop_preset(size):
    settings = st.desktop_settings(*size)
    assert settings["Frontend"]["SetupDone"] == settings["Player"]["StartupWizardVersion"] == 1
    assert settings["Player"]["SyncMode"] == 3
    assert settings["PlayerVR"]["AskToTurnOn"] == 2
    assert settings["Plugin.DOF"]["Enable"] == 0
    for plugin in ("PUP", "B2S", "PinMAME", "VPMU", "Nixie"):
        assert settings["Plugin." + plugin]["Enable"] == 1
    sv = settings["ScoreView"]
    assert sv["ScoreViewOutput"] == 1 and sv["ScoreViewWndX"] + sv["ScoreViewWidth"] < size[0]


def test_bundle_includes_private_profile_without_personal_data(tmp_path, monkeypatch):
    app = Setup(tmp_path, log_to_file=False)
    exe = tmp_path / "player" / st.EXE
    exe.parent.mkdir()
    (exe.parent / st.MARKER).touch()
    monkeypatch.setattr(app, "vpx_executable", lambda vr: exe)
    app.settings.update(volume=77, default_engine="auto", vpx_arguments="-Ini secret.ini",
                        games=[dict(image="secret.raw")], token="secret")
    ini = exe.parent / "VPinballX.ini"
    ini.write_text("[Player]\nSyncMode=1\nPlayfieldWidth=secret\n[Plugin.VPMU]\nEnable=1\nPinMAMEPath=secret\n")
    st.save_profile(tmp_path, exe, ini, {"Player": {"SyncMode": 3}})
    plug = st.Plugin("VPMU", "1.2.7", exe.parent / "plugins/vpmu", True)
    monkeypatch.setattr(st, "plugins", lambda *_: {"vpmu": plug})
    files = support.settings_bundle(app)
    assert set(files) == {"settings.json", "vpx.json"}
    assert "secret" not in str(files) and str(tmp_path) not in str(files)
    assert json.loads(files["settings.json"])["volume"] == 77
    vpx = json.loads(files["vpx.json"])
    assert vpx["settings"]["Player"] == {"SyncMode": "3"}
    assert vpx["plugins"]["VPMU"]["enabled"] is True
    for diagnostics in (False, True):
        if diagnostics:
            files["support-report.txt"] = "optional report"
        path = tmp_path / "support.zip"
        support.write_bundle(path, files)
        with ZipFile(path) as archive:
            assert {n: archive.read(n).decode() for n in archive.namelist()} == files
