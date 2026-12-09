import json
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import native_card
import native_session
from native_rig import NativeRig
import padcabinet
import padcontroller as pc
import padmigrate
import play_spike2
import vpxshadow

from test_pad1571_cabinet_strips_dof import IDENT, FakeDOF, _data, _device, _line, _tables


def test_staged_shadow_restores_shared_dof_without_b2s(tmp_path, monkeypatch):
    table = tmp_path / "Iron Maiden (PAD).vpx"
    original = 'Const cGameName = "IM_LOTB"\nExecuteGlobal GetTextFile("controller.vbs")'
    with monkeypatch.context() as prep:
        prep.setattr(padmigrate, "shadow_dof_script", lambda script: script)
        old, _ = vpxshadow.patch(original, pc.padlaunch.table_map("iron_maiden_le"))
    assert 'Controller.PadShadowDOFInit' not in old
    monkeypatch.setattr(play_spike2, "embedded_script", lambda _: old)
    play_spike2._stage_native_dof_scripts(table, use_native=False)
    fixed = table.with_suffix(".vbs").read_text(encoding="utf-8-sig")
    assert 'padShadowRom = Eval("cGameName")' in fixed
    assert "Controller.PadShadowDOFInit(padNativeRun," in fixed
    assert "If PadB2SAttached Or PadShadowDOFOn Then Controller.PadB2SDOF" in fixed
    assert fixed.count("Controller.PadDOFFinish") == 1
    assert padmigrate.shadow_dof_script(fixed) == fixed

    source = (
        "Sub DOF(DOFevent, State)\r\n\tIf B2SOn Then\r\nEnd Sub\r\n"
        "Sub DOFALT(DOFevent, State)\r\n\tIf B2SOnALT Then\r\nEnd Sub\r\n"
    )
    pattern = re.search(r're\.Pattern = "(\(\\bSub[^"]+)"', fixed).group(1)
    transformed, count = re.subn(pattern, r"\1(B2SOn Or PadShadowDOFOn)\2", source, flags=re.I)
    assert count == 1
    assert re.search(r"Sub DOF\(DOFevent, State\)\s+If \(B2SOn Or PadShadowDOFOn\) Then", transformed)
    assert re.search(r"Sub DOFALT\(DOFevent, State\)\s+If B2SOnALT Then", transformed)


def test_staged_shadow_upgrades_a_table_prepared_by_082(tmp_path):
    table = tmp_path / "Foo Fighters.vpx"
    sidecar = table.with_suffix(".vbs")
    sidecar.write_text(
        'Dim PadB2S, PadManagedB2SDOF, PadB2SAttached, PadShadowDOFOn\n'
        '\tPadB2SText = re.Replace(t, "PadSendShadowDOF ")\n'
        'Sub PadSendShadowDOF(eventNumber, level)\n'
        '\tPadShadowDOFOn = CBool(Controller.PadShadowDOFInit(padNativeRun, (VersionMajor = 10 And VersionMinor = 8)))\n'
        '\tController.PadDOFFinish\n', encoding="utf-8",
    )
    play_spike2._stage_native_dof_scripts(table)
    updated = sidecar.read_text(encoding="utf-8-sig")
    assert '(B2SOn Or PadShadowDOFOn)' in updated
    assert 'padShadowRom))' in updated
    assert updated.count('Controller.PadShadowDOFInit') == 1
    assert updated.count('Controller.PadDOFFinish') == 1


@pytest.mark.parametrize('explicit_path', [True, False])
def test_native_auto_uses_the_launch_cabinet(tmp_path, monkeypatch, explicit_path):
    exe = tmp_path / "VPinballX_BGFX64.exe"
    cabinet = tmp_path / "launch"
    (cabinet / "directoutputconfig").mkdir(parents=True)
    default = tmp_path / "app-settings"
    ini = tmp_path / "custom.ini"
    ini.write_text('[Plugin.DOF]\n' + ('DOFPath = launch\n' if explicit_path else ''), encoding="utf-8")
    args = ['-Ini', 'custom.ini', '-PrefPath', 'unused' if explicit_path else 'launch']
    monkeypatch.setattr(pc, '_vpx_10_9_info', lambda: ([], '', '', str(default), ''))
    assert not pc._native_dof_eligible('auto')[0]
    base = play_spike2._launch_dof_base(exe, args)
    assert pc._native_dof_eligible('auto', base=base) == (True, str(cabinet))
    (default / "directoutputconfig").mkdir(parents=True)
    (cabinet / "directoutputconfig").rmdir()
    assert pc._native_dof_eligible('auto')[0]
    assert pc._native_dof_eligible('auto', base=base) == (False, str(cabinet))


def test_staged_metallica_can_start_native_dof_when_backglass_is_off(tmp_path, monkeypatch):
    table = tmp_path / "Metallica (PAD).vpx"
    monkeypatch.setattr(play_spike2, "embedded_script", lambda _: 'ExecuteGlobal GetTextFile("PADSPIKE2.vbs")')
    helper = tmp_path / "PADSPIKE2.vbs"
    helper.write_bytes(Path(play_spike2.__file__).with_name(helper.name).read_bytes())
    play_spike2._stage_native_dof_scripts(table)
    adjusted = helper.read_text()
    assert "Controller.PadNativeDOFInit(PadB2SGameName, nativeRun)" in adjusted
    assert "Controller.PadDOFInit(PadB2SGameName, dofTable" in adjusted
    assert 'If PadB2SDisabled Then PadLog "B2S.Server: off' in adjusted
    assert not table.with_suffix(".vbs").exists()


def test_native_dof_method_starts_native_host_through_bridge(monkeypatch):
    fake = SimpleNamespace(up=True, rom="IM_LOTB")
    host = Mock(return_value=fake)
    monkeypatch.setattr(pc, "DofHost", host)
    monkeypatch.setattr(pc, "_native_dof_eligible", lambda: (True, "base"))
    monkeypatch.setattr(pc, "_dof_backend_preference", lambda: "native")
    monkeypatch.setattr(pc, "dof_config", None)
    monkeypatch.setattr(native_session, "dof_settings", lambda session: ("Iron Maiden.vpx", None))
    instance = pc.PadController.__new__(pc.PadController)
    instance.bridge = pc.Bridge()
    try:
        assert instance._get("padnativedofinit", ("IM_LOTB", "session"))
        host.assert_called_once_with("IM_LOTB", "Iron Maiden.vpx", factory=None, backend="native")
        monkeypatch.setattr(pc, "_native_dof_eligible", lambda: (False, "base"))
        assert not instance._get("padnativedofinit", ("IM_LOTB", "session"))
    finally:
        instance.bridge.dof = None


@pytest.mark.parametrize('backend', ['native', 'legacy'])
def test_shared_shadow_route_uses_the_session_backend(backend, tmp_path, monkeypatch):
    base = tmp_path / 'cabinet'
    original = str(tmp_path / 'Original Table.vpx')
    (tmp_path / native_session.SESSION_RECORD).write_text(json.dumps({
        'session': str(tmp_path), 'title': 'foo_fighters_pro', 'dof_backend': backend,
        'dof_base': str(base), 'original_table': original, 'dof_strips': [0, 1],
    }), encoding='utf-8')
    host = Mock(return_value=SimpleNamespace(up=True, rom='cabinet_rom', expression_plan=(240, 12)))
    lookup = Mock(return_value='cabinet_rom')
    monkeypatch.setattr(pc, 'DofHost', host)
    monkeypatch.setattr(pc, 'dof_rom_for', lookup)
    monkeypatch.setattr(pc, '_dof_backend_preference', lambda: 'auto')
    monkeypatch.setattr(pc.padlaunch, 'kit_load', lambda: {})
    monkeypatch.setattr(padcabinet, 'cabinet_strips', lambda *args, **kwargs: {'source': 'blades'})
    bridge = pc.Bridge()
    assert bridge.shadow_dof_init(str(tmp_path), rom='foo')
    if backend == 'native':
        lookup.assert_called_once_with('foo', original, dirs=[str(base)])
        host.assert_called_once_with('cabinet_rom', original, factory=None, backend='native',
                                     native_cabinet=('foo_fighters_pro', {}, True, str(base)),
                                     native_coils={}, native_events=frozenset())
        assert bridge._auto_strips == (240, 12)
    else:
        lookup.assert_called_once_with('foo', original)
        host.assert_called_once_with('cabinet_rom', original, factory=None, backend='legacy')


@pytest.mark.parametrize(("blades", "speakers", "expected"), [
    (True, True, ("blades", 2)), (False, True, ("speakers", 7)), (False, False, None),
])
def test_native_launch_publishes_device_tables_before_engine(tmp_path, monkeypatch, blades, speakers, expected):
    name = "metallica_spike"
    launch = native_session.NativeLaunch(name, tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.upper = tmp_path / "upper"
    profile = native_card.CardProfile(name, 2, 1, 3, f"/{name}", "hash", {}, IDENT, False,
                                      device_table=_device(blades=blades, speakers=speakers))

    def engine(command, log, env):
        assert not launch.scratch.exists()
        rig = SimpleNamespace(session=launch.session, tables_dir=lambda _: "unused")
        tables = NativeRig.cabinet_tables_dir(rig, name)
        result = padcabinet.cabinet_strips(tables)
        assert (None if result is None else (result["source"], result["node"])) == expected
        assert launch.scratch == Path(command[command.index("--volatile") + 1])
        return None, None, 123

    monkeypatch.setattr(native_session, "start_engine", engine)
    monkeypatch.setattr(native_session, "process_stamp", lambda process: "timestamp")
    monkeypatch.setattr(launch, "_close_engine", lambda *args: None)
    with launch._attempt:
        launch._start_attempt(profile)


@pytest.mark.parametrize("blades,speakers,domes,expected", [
    (True, True, True, "blades"),
    (False, True, True, "speakers"),
    (False, False, True, "dome lamps"),
    (False, False, False, None),
])
def test_native_colour_source_by_device_layout(tmp_path, blades, speakers, domes, expected):
    root = Path(_tables(tmp_path, blades=blades, speakers=speakers))
    if domes:
        stage_domes(root)
    source = padcabinet.cabinet_strips(root, allow_rom_fallbacks=True)
    assert (source["source"] if source else None) == expected


def stage_domes(root):
    with (root / "group_node_exact.txt").open("a", encoding="utf-8") as file:
        file.write("8 10\n")
    with (root / "node_ident.txt").open("a", encoding="utf-8") as file:
        file.write("node=10 type=ws2812node code=23 part=0x1234 hex=w.hex group=8 name=DOME RGB\n")
    with (root / "device_xy.txt").open("a", encoding="utf-8") as file:
        for colour, index in (("G", 0), ("R", 1), ("B", 2)):
            file.write(_line(f"INTELLIGENT DOME 1-{colour}", 8, index) + "\n")
        file.write(_line("INTELLIGENT DOME 2-R", 8, 4) + "\n")


@pytest.mark.parametrize("speaker_plan", [False, True])
def test_rgb_domes_feed_native_dof_with_dimmed_speakers(tmp_path, monkeypatch, speaker_plan):
    import time

    root = Path(_tables(tmp_path, blades=False, speakers=False))
    stage_domes(root)
    bridge = pc.Bridge()
    sink = FakeDOF()
    bridge.set_game("rush_le")
    rig = NativeRig.__new__(NativeRig)
    rig.dof_strips = (1100, 1, 1600, "speakers") if speaker_plan else (1100, 1, 1484)
    rig.original_table = "Synthetic table.vpx"
    bridge.rig = rig
    monkeypatch.setattr(pc.padlaunch, "kit_load", lambda: {})
    monkeypatch.setattr(native_session, "dof_settings", lambda _: (rig.original_table, rig.dof_strips))
    assert bridge.dof_init("synthetic", rig.original_table, factory=lambda: sink,
                           native_run="test-session", backend="native")
    try:
        bridge._read_cabinet(tables_dir=str(root))
        assert bridge.cab_strips["source"] == "dome lamps"
        assert len(bridge.cab_strips["sides"][0]) == 1
        assert bridge.b2s is None
        for channels, expected in (
            ({(10, 1): 255}, {("E", 1100, 255), ("E", 1108, 255), ("E", 1600, 64)}),
            ({(10, 2): 153}, {("E", 1100, 0), ("E", 1105, 153), ("E", 1113, 153), ("E", 1605, 38)}),
        ):
            if not speaker_plan:
                expected = {event for event in expected if event[1] < 1600}
            bridge._poll_dof(_data(pc, channels))
            deadline = time.monotonic() + 1
            while not expected.issubset(sink.got) and time.monotonic() < deadline:
                time.sleep(.005)
            assert expected.issubset(sink.got)
        assert not any(kind == "E" and 1484 <= number <= 1491 for kind, number, _ in sink.got)
    finally:
        bridge.dof_finish()


def test_expression_brightness_scales_strips_and_speakers(tmp_path, monkeypatch):
    import time

    root = Path(_tables(tmp_path, blades=False, speakers=False))
    stage_domes(root)
    bridge = pc.Bridge()
    sink = FakeDOF()
    bridge.set_game("rush_le")
    rig = NativeRig.__new__(NativeRig)
    rig.dof_strips = (1100, 1, 1600, "speakers")
    rig.original_table = "Synthetic table.vpx"
    bridge.rig = rig
    monkeypatch.setattr(
        pc.padlaunch, "kit_load",
        lambda: {"cabinet": {"expression_brightness": 50, "speaker_brightness": 60}},
    )
    monkeypatch.setattr(native_session, "dof_settings", lambda _: (rig.original_table, rig.dof_strips))
    assert bridge.dof_init("synthetic", rig.original_table, factory=lambda: sink,
                           native_run="test-session", backend="native")
    try:
        bridge._read_cabinet(tables_dir=str(root))
        bridge._poll_dof(_data(pc, {(10, 1): 255}))
        scaled = {("E", 1100, 128), ("E", 1108, 128), ("E", 1600, 153)}
        deadline = time.monotonic() + 1
        while not scaled.issubset(sink.got) and time.monotonic() < deadline:
            time.sleep(.005)
        assert scaled.issubset(sink.got)
    finally:
        bridge.dof_finish()


def test_scripted_toys_keep_native_dof_without_b2s_or_rgb_source(tmp_path, monkeypatch):
    import time

    root = Path(_tables(tmp_path, blades=False, speakers=False))
    controller = pc.PadController.__new__(pc.PadController)
    controller.bridge = bridge = pc.Bridge()
    bridge.set_game("rush_le")
    bridge.rig = NativeRig.__new__(NativeRig)
    bridge.rig.dof_strips = (1100, 1)
    sink = FakeDOF()
    dof_host = pc.DofHost
    monkeypatch.setattr(pc, "DofHost", lambda rom, table, **kwargs: dof_host(
        rom, table, factory=lambda: sink, backend=kwargs.get("backend"),
    ))
    monkeypatch.setattr(pc, "_native_dof_eligible", lambda: (True, "base"))
    monkeypatch.setattr(pc.padlaunch, "kit_load", lambda: {})
    monkeypatch.setattr(native_session, "dof_settings",
                        lambda _: ("Synthetic table.vpx", bridge.rig.dof_strips))
    try:
        assert controller._get("padnativedofinit", ("synthetic", "session"))
        bridge._read_cabinet(tables_dir=str(root))
        assert bridge.cab_strips is None and bridge.b2s is None
        controller._get("paddof", ("E", 42, 1))
        deadline = time.monotonic() + 1
        while ("E", 42, 1) not in sink.got and time.monotonic() < deadline:
            time.sleep(.005)
        assert ("E", 42, 1) in sink.got
    finally:
        bridge.dof_finish()


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_staged_legacy_shadow_script_keeps_b2s_and_runs_native_dof_without_it(newline):
    script = newline.join([
        'Const cGameName = "custom_table"',
        "'==== PAD: the Spike 2 emulator drives this table (vpxshadow.py) ====",
        'Dim PadB2S',
        "Function PadB2SText(t)",
        '\tPadB2SText = re.Replace(t, "PadB2SCtl.B2S")',
        'End Function',
        'Sub Table1_Init',
        '\tController.Run GetPlayerHWnd',
        'End Sub',
        'Sub Table1_Exit',
        '\tController.PadB2SFinish',
        'End Sub',
        '',
    ])
    patched = play_spike2._shadow_native_dof(script)
    assert patched != script
    assert play_spike2._shadow_native_dof(patched) == patched
    assert "Dim PadB2S, PadShadowNativeDOF" in patched
    assert 'If Not CBool(B2SOn) And Len(padNativeRom) > 0' in patched
    assert 'Controller.PadNativeDOFInit(padNativeRom, padNativeSession)' in patched
    assert 'Controller.PadDOF "E", eventNumber, level' in patched
    assert 'PadB2SCtl.B2SSetData eventNumber, level' in patched
    assert 'If PadShadowNativeDOF Then Controller.PadDOFFinish' in patched
    assert "\\bPadB2SCtl\\.B2SSetData[ \\t]+(?=DOFevent\\b)" in patched


def test_native_expression_topper_only_uses_complete_rgb_pixels(tmp_path):
    root = Path(_tables(tmp_path, blades=False, speakers=False))
    with (root / "group_node_exact.txt").open("a", encoding="utf-8") as file:
        file.write("9 14\n")
    with (root / "node_ident.txt").open("a", encoding="utf-8") as file:
        file.write("node=14 type=ws2812node code=23 group=9 name=TOPPER LIGHTS\n")
    with (root / "device_xy.txt").open("a", encoding="utf-8") as file:
        file.write(_line("ETOPPER ORNAMENT", 9, 0) + "\n")
        for color, index in (("G", 3), ("R", 4), ("B", 5)):
            file.write(_line(f"ETOPPER DOME 1-{color}", 9, index) + "\n")
    assert padcabinet.cabinet_strips(root) is None
    source = padcabinet.cabinet_strips(root, allow_rom_fallbacks=True)
    assert source["source"] == "expression topper"
    assert source["sides"] == [[{"G": (14, 3), "R": (14, 4), "B": (14, 5)}]] * 2
    stage_domes(root)
    # Both accessory sources can be present. The existing dome path gets priority.
    assert padcabinet.cabinet_strips(root, allow_rom_fallbacks=True)["source"] == "dome lamps"


SHADOW_TITLES = sorted(
    path.name.removesuffix(".shadow.json")
    for path in Path(vpxshadow.__file__).parent.glob("*.shadow.json")
)


@pytest.mark.parametrize("title", SHADOW_TITLES)
def test_native_dof_route_accepts_each_bundled_shadow_map(title):
    source = 'Const cGameName = "test_game"\nExecuteGlobal GetTextFile("controller.vbs")'
    script, _ = vpxshadow.patch(source, pc.padlaunch.table_map(title))
    assert "Controller.PadShadowDOFInit(" in script
    assert "If PadB2SAttached Or PadShadowDOFOn Then Controller.PadB2SDOF" in script
