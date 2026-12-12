from pathlib import Path
import json
import struct
from unittest.mock import Mock

import pytest

from spike2_vpx_setup import Setup
from spike2_vpx import standalone as st, standalone_ui, window_layout as layout, map_port, vpmu
import padvpx


def test_explicit_choice_only(tmp_path, monkeypatch):
    app = Setup(tmp_path, log_to_file=False)
    installed = tmp_path / st.EXE
    installed.touch()
    default = Mock(return_value=installed)
    monkeypatch.setattr(app, "vpx_executable", default)
    monkeypatch.setattr(app, "_supported_vpx", lambda _: True)
    assert standalone_ui.needs_choice(app)
    default.assert_not_called()
    app.settings["vpx_exe"] = str(installed)
    assert not standalone_ui.needs_choice(app)
    installed.unlink()
    default.return_value = None
    assert not standalone_ui.needs_choice(app)
    default.assert_not_called()


def test_welcome_only_once_even_if_closed_or_deferred(tmp_path):
    app = Setup(tmp_path, log_to_file=False)
    assert standalone_ui.needs_choice(app)
    standalone_ui.remember_welcome(app)
    reopened = Setup(tmp_path, log_to_file=False)
    assert not standalone_ui.needs_choice(reopened)
    assert not reopened.settings.get("vpx_exe")
    assert not reopened.settings.get("default_engine")
    assert standalone_ui.needs_choice(Setup(tmp_path / "other", log_to_file=False))


@pytest.mark.parametrize("settings", [{"vpx_dir": "missing"}, {"games": [{"title": "demo"}]}])
def test_existing_profiles_skip_welcome(tmp_path, settings):
    app = Setup(tmp_path, log_to_file=False)
    app.settings.update(settings)
    app.save()
    assert not standalone_ui.needs_choice(Setup(tmp_path, log_to_file=False))


@pytest.mark.parametrize("size", [(640, 480), (1280, 720), (1920, 1040), (1080, 1920), (3440, 1440)])
@pytest.mark.parametrize("score", [1360/768, 800/480, 4, 1280/390])
def test_windows_fit_without_overlap(size, score):
    width, height = size
    settings = layout.windows(width, height, 35, 50, score=score, playfield=0.52)
    rects = []
    for name in ("Playfield", "ScoreView", "Backglass"):
        values = settings["Player" if name == "Playfield" else name]
        x, y, w, h = [values[name + k] for k in ("WndX", "WndY", "Width", "Height")]
        assert values[name + "FullScreen"] == 0
        assert x >= 35 and y >= 50 and w > 0 and h > 0
        assert x+w <= width+35 and y+h <= height+50
        if name == "ScoreView":
            assert abs(w / h - score) < 0.03
        if name == "Playfield":
            assert abs(w / h - 0.52) < 0.01
        for a,b,c,d in rects:
            assert x >= c or y >= d or x+w <= a or y+h <= b
        rects.append((x,y,x+w,y+h))


def test_driver_dimensions_and_camera(tmp_path, monkeypatch):
    import olefile
    assert layout.score_aspect("jb60_111h", "james_bond_60th_le") == 800 / 480
    assert layout.score_aspect("ccr_117") == 4
    assert layout.score_aspect("kkong_101", "king_kong_pro") == 1360 / 768
    assert layout.playfield_aspect(tmp_path / "missing.vpx") == 9 / 16
    from unittest.mock import MagicMock
    ole = MagicMock()
    values = {"LEFT": 0, "RGHT": 900, "BOTM": 2000, "TOPX": 0, "INCL": 30}
    ole.__enter__.return_value.openstream.return_value.read.return_value = b"".join(
        struct.pack("<I4sf", 8, key.encode(), value) for key, value in values.items())
    monkeypatch.setattr(olefile, "OleFileIO", lambda _: ole)
    assert layout.playfield_aspect("table.vpx") == pytest.approx(0.519615, rel=1e-5)


def test_session_layout_respects_manual_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(layout, "work_area", lambda: (800, 600))
    src = tmp_path / "source.ini"
    target = tmp_path / "launch.ini"
    exe = tmp_path / st.EXE
    (tmp_path / st.MARKER).write_text(json.dumps({"desktop_windows": layout.windows(1920, 1080)}))
    for section, values in st.desktop_settings(1920, 1080).items():
        padvpx.vpx_ini_set(values, section=section, path=src)
    original = src.read_bytes()
    rom = vpmu.RomSet("ccr_117", "ccr_117", "", {})
    st.session_windows(exe, src, target, tmp_path / "game.vpx", rom)
    assert src.read_bytes() == original and target.is_file()
    padvpx.vpx_ini_set({"ScoreViewWidth": 789}, section="ScoreView", path=src)
    target.write_text("preserved")
    st.session_windows(exe, src, target, tmp_path / "game.vpx", rom)
    assert target.read_text() == "preserved"


def test_map_content_and_game_binding(tmp_path):
    base = tmp_path / "plain.shadow.json"
    base.write_text(json.dumps(dict(title="plain", game="sample", switches={"hit": {"id": 4}},
                                    trough={"switches": [4]}, detect=["marker"])))
    imported = tmp_path / "variant.vpxmap.json"
    imported.write_text(json.dumps(dict(title="variant", base_map=base.name)))
    mapping, kind = map_port.resolve(imported, "sample", "marker")
    assert kind == "shadow" and "base_map" not in mapping
    with pytest.raises(ValueError, match="belongs"):
        map_port.resolve(imported, "other")
    with pytest.raises(ValueError, match="detection"):
        map_port.resolve(imported, "sample", "different")
    mapping.update(cabinet={"start": 1004}, solenoids={"2": {"coil": [8, 4]}},
                   lamps={"L1": {"leds": [[4, 6], [5, 7]]}})
    out, warnings = map_port.translate(mapping, dict(switches={"4": 91}, coils={"8,4": 8}, leds={"4,6": 2}))
    assert out["switches"]["hit"]["id"] == out["cabinet"]["start"] == 91
    assert out["solenoids"]["2"]["number"] == 8
    assert out["lamps"]["L1"] == [2, None] and len(warnings) == 1


def test_bundled_maps_are_classified_by_content():
    for info in padvpx.maps().values():
        mapping, kind = map_port.resolve(Path(info["map"]), info["game"])
        if kind == "vpxmap":
            assert info["game"] == "godzilla_le"
        if info["kind"] == "shadow":
            assert kind == "shadow"
        map_port.translate(mapping, dict(switches={}, coils={}, leds={}))
