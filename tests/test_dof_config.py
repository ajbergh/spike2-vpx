import sys
from pathlib import Path

from spike2_vpx import dof_config

VPX = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
if str(VPX) not in sys.path:
    sys.path.insert(0, str(VPX))

import padcabinet  # noqa: E402
import padcontroller  # noqa: E402


def test_uses_configured_cabinet_and_lists_strips_and_other_toys(tmp_path):
    config = tmp_path / "Config"
    config.mkdir()
    cabinet = config / "My cabinet.xml"
    cabinet.write_text("""<Cabinet xmlns="urn:dof">
      <OutputControllers><TeensyStripController><Name>Strip driver</Name></TeensyStripController></OutputControllers>
      <Toys>
        <LedStrip><Name>LeftStrip</Name><OutputControllerName>Strip driver</OutputControllerName>
          <Width>1</Width><Height>96</Height></LedStrip>
        <DigitalOutput><Name>Knocker</Name></DigitalOutput>
      </Toys>
    </Cabinet>""", encoding="utf-8")
    (config / "Cabinet.xml").touch()
    (config / "GlobalConfig_B2SServer.xml").write_text(
        r"<GlobalConfig><CabinetConfigFilePatterns><FilePattern>{GlobalConfigDir}\My cabinet.xml</FilePattern>"
        r"</CabinetConfigFilePatterns></GlobalConfig>", encoding="utf-8")

    assert dof_config.find_cabinet([tmp_path / "x64"]) == cabinet
    controllers, toys = dof_config.read_cabinet(cabinet)
    assert controllers == {"Strip driver"}
    assert [(toy.name, toy.kind, toy.position, toy.pixels) for toy in toys] == [
        ("LeftStrip", "LedStrip", "left", 96), ("Knocker", "DigitalOutput", "", None)]


def test_finds_cabinet_beside_table_without_a_dof_install_path(tmp_path):
    cabinet = tmp_path / "Cabinet.xml"
    cabinet.touch()
    assert dof_config.find_cabinet([], tmp_path / "table.vpx") == cabinet


def test_strip_mode_and_cell_parsing():
    assert padcabinet.strip_mode({}) == "auto"
    assert padcabinet.strip_mode(padcabinet.update({}, dof_strips=200)) == "manual"
    off_kit = padcabinet.set_strip_mode({}, "off")
    assert padcabinet.strip_mode(off_kit) == "off"
    assert padcabinet.settings(off_kit)["dof_strips"] == 0
    lines = padcabinet.strip_dof_lines(300, 24)
    assert padcabinet.parse_strip_dof_cell(lines["left"]) == (300, 24)
    assert padcabinet.parse_strip_dof_cell(lines["right"]) == (300 + 24 * 8, 24)
    assert padcabinet.parse_strip_dof_cell("S48 Red AW100 AH100") is None


def _write_dof_setup(tmp_path, *, ini_text, outputs_xml):
    config = tmp_path / "Config"
    ini_dir = config / "Inis"
    config.mkdir()
    ini_dir.mkdir()
    (config / "GlobalConfig_B2SServer.xml").write_text(
        "<GlobalConfig>"
        f"<CabinetConfigFilePattern>{config / 'Cabinet.xml'}</CabinetConfigFilePattern>"
        f"<IniFilesPath>{ini_dir}</IniFilesPath>"
        "</GlobalConfig>",
        encoding="utf-8",
    )
    (config / "Cabinet.xml").write_text(
        "<Cabinet>"
        "<OutputControllers><TeensyStripController><Name>Teensy</Name></TeensyStripController></OutputControllers>"
        "<Toys>"
        "<LedStrip><Name>PF Back</Name><OutputControllerName>Teensy</OutputControllerName><Width>1</Width><Height>30</Height></LedStrip>"
        "<LedStrip><Name>PF Left</Name><OutputControllerName>Teensy</OutputControllerName><Width>1</Width><Height>48</Height></LedStrip>"
        "<LedStrip><Name>PF Right</Name><OutputControllerName>Teensy</OutputControllerName><Width>1</Width><Height>48</Height></LedStrip>"
        "<LedWizEquivalent><Name>LWE 30</Name><LedWizNumber>30</LedWizNumber>"
        f"<Outputs>{outputs_xml}</Outputs></LedWizEquivalent>"
        "</Toys></Cabinet>",
        encoding="utf-8",
    )
    ini_path = ini_dir / "directoutputconfig30.ini"
    ini_path.write_bytes(ini_text.encode("utf-8"))
    return ini_path


def test_auto_configure_picks_free_block_syncs_ini_and_respects_custom_rules(tmp_path):
    outputs_xml = (
        "<LedWizEquivalentOutput><OutputName>PF Back</OutputName><LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "<LedWizEquivalentOutput><OutputName>PF Left</OutputName><LedWizEquivalentOutputNumber>4</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "<LedWizEquivalentOutput><OutputName>PF Right</OutputName><LedWizEquivalentOutputNumber>7</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
    )
    ini_text = (
        "[Colors DOF]\r\nRed=#FF0000\r\n\r\n"
        "[Config DOF]\r\n"
        "afm,S1 Red AW100 AH100,E250 Blue AW100 AH100,S3 Green AW100 AH100\r\n"
        "rush_le,S5 Red AW100 AH100,,\r\n"
        "godzilla,S7 Red AW100 AH100,S8 Blue AW100 AH100,S9 Green AW100 AH100\r\n"
    )
    ini_path = _write_dof_setup(tmp_path, ini_text=ini_text, outputs_xml=outputs_xml)

    plan = dof_config.auto_configure([tmp_path / "x64"], {}, roms=["rush_le", "jaws_le", "godzilla"])
    assert plan.active and plan.parts == 24
    # E250 is used in afm, so auto skips E200..E299 and starts cleanly at E300.
    assert plan.base == 300
    assert plan.summary_base == 0
    assert plan.sync is not None
    assert plan.sync.updated_roms == ("rush_le", "jaws_le")
    assert plan.sync.skipped_custom_roms == ("godzilla",)
    assert plan.needs_replace is True
    assert ini_path.with_name("directoutputconfig30.ini.spike2vpx.bak").is_file()

    raw = ini_path.read_bytes()
    assert b"\r\n" in raw
    doc = dof_config.parse_ini(ini_path)
    rows = {rom: cells for _idx, rom, cells in doc.rows}
    lines = padcabinet.strip_dof_lines(300, 24)
    assert rows["afm"] == ["S1 Red AW100 AH100", "E250 Blue AW100 AH100", "S3 Green AW100 AH100"]
    assert rows["rush_le"] == ["S5 Red AW100 AH100", lines["left"], lines["right"]]
    assert rows["jaws_le"] == ["", lines["left"], lines["right"]]
    assert rows["godzilla"] == ["S7 Red AW100 AH100", "S8 Blue AW100 AH100", "S9 Green AW100 AH100"]

    # Second pass reuses E300 without changing rush_le or jaws_le.
    again = dof_config.auto_configure([tmp_path / "x64"], {}, roms=["jaws_le"])
    assert again.base == 300
    assert again.sync.already_ok_roms == ("jaws_le",)
    assert not again.sync.updated_roms

    # Explicit replace overwrites godzilla's strip columns when requested.
    replaced = dof_config.auto_configure([tmp_path / "x64"], {}, roms=["godzilla"], replace_existing=True)
    assert replaced.sync.updated_roms == ("godzilla",)
    assert not replaced.needs_replace
    assert next(cells for _, rom, cells in dof_config.parse_ini(ini_path).rows if rom == "godzilla")[0] == "S7 Red AW100 AH100"


def test_auto_configure_handles_rgb_gap_slots_and_controller_runtime(tmp_path):
    # Outputs 1 (col 1) and 7 (col 3), with col 2 unmapped in Cabinet.xml.
    outputs_xml = (
        "<LedWizEquivalentOutput><OutputName>PF Left</OutputName><LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "<LedWizEquivalentOutput><OutputName>PF Right</OutputName><LedWizEquivalentOutputNumber>7</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
    )
    ini_text = "[Config DOF]\nafm,S1 Red,,S2 Blue\n"
    ini_path = _write_dof_setup(tmp_path, ini_text=ini_text, outputs_xml=outputs_xml)

    from test_pad1571_cabinet_strips_dof import _tables

    bridge = padcontroller.Bridge()
    bridge.set_game("rush_le")
    bridge._read_cabinet(_tables(tmp_path), kit={}, dof_dirs=[tmp_path / "x64"])
    assert bridge.cab["dof_strips"] == 200
    assert bridge.cab["strip_parts"] == 24
    rows = {rom: cells for _idx, rom, cells in dof_config.parse_ini(ini_path).rows}
    lines = padcabinet.strip_dof_lines(200, 24)
    assert rows["rush_le"] == [lines["left"], "", lines["right"]]


def test_auto_configure_requires_confirmed_strip_columns(tmp_path):
    ini_dir = tmp_path / "Config"
    ini_dir.mkdir()
    lines = padcabinet.strip_dof_lines(400, 12)
    (ini_dir / "directoutputconfig30.ini").write_text(
        f"[Config DOF]\nrush_le,{lines['left']},{lines['right']}\n", encoding="utf-8"
    )
    plan = dof_config.auto_configure([tmp_path / "x64"], {}, roms=["rush_le"])
    assert plan.active is False
    assert plan.base == 0


def test_dof_page_defaults_to_auto_and_hides_manual_fields(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from spike2_vpx import dof

    outputs_xml = (
        "<LedWizEquivalentOutput><OutputName>PF Left</OutputName><LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "<LedWizEquivalentOutput><OutputName>PF Right</OutputName><LedWizEquivalentOutputNumber>4</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
    )
    _write_dof_setup(tmp_path, ini_text="[Config DOF]\nrush_le,,\n", outputs_xml=outputs_xml)

    kit_state = {}
    monkeypatch.setattr(dof.padlaunch, "kit_load", lambda: dict(kit_state))
    monkeypatch.setattr(dof.padlaunch, "kit_save", lambda data: kit_state.clear() or kit_state.update(data))
    monkeypatch.setattr(dof.padcontroller, "_dof_dirs", lambda: [tmp_path / "x64"])
    monkeypatch.setattr(dof.padcontroller, "dof_dll_candidates", lambda _dirs: [])

    try:
        root = tk.Tk()
    except tk.TclError:
        import pytest
        pytest.skip("Tcl/Tk unavailable")
    try:
        root.withdraw()
        frame = ttk.Frame(root)
        page = dof.DofPage(root, frame)
        assert page._current_mode() == "auto"
        assert not page.manual_frame.winfo_ismapped()
        page.refresh(scan=True)
        assert "E200–E583" in page.status.get()
        page.mode_label.set("Manual")
        page.mode_changed()
        assert padcabinet.strip_mode(kit_state) == "manual"
        assert page.event.get() == "200"
        assert page.parts.get() == "24"
    finally:
        root.destroy()


def test_auto_configure_does_not_repurpose_undercab_and_speakers(tmp_path):
    config = tmp_path / "Config"
    config.mkdir()
    (config / "Cabinet.xml").write_text(
        "<Cabinet>"
        "<OutputControllers><Pinscape><Name>Pinscape</Name></Pinscape></OutputControllers>"
        "<Toys>"
        "<DigitalOutput><Name>Left Flipper</Name><OutputControllerName>Pinscape</OutputControllerName></DigitalOutput>"
        "<RGBAToy><Name>Start Button</Name><OutputControllerName>Pinscape</OutputControllerName></RGBAToy>"
        "<RGBAToy><Name>Undercab</Name><OutputControllerName>Pinscape</OutputControllerName></RGBAToy>"
        "<RGBAToy><Name>Speaker Rings</Name><OutputControllerName>Pinscape</OutputControllerName></RGBAToy>"
        "<LedWizEquivalent><Name>LWE 1</Name><LedWizNumber>1</LedWizNumber><Outputs>"
        "<LedWizEquivalentOutput><OutputName>Left Flipper</OutputName><LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "<LedWizEquivalentOutput><OutputName>Start Button</OutputName><LedWizEquivalentOutputNumber>2</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "<LedWizEquivalentOutput><OutputName>Undercab</OutputName><LedWizEquivalentOutputNumber>5</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "<LedWizEquivalentOutput><OutputName>Speaker Rings</OutputName><LedWizEquivalentOutputNumber>8</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "</Outputs></LedWizEquivalent>"
        "</Toys></Cabinet>",
        encoding="utf-8",
    )
    # 4 active columns + 2 spare trailing ports = 6 columns
    ini_path = config / "directoutputconfig.ini"
    ini_path.write_text("[Config DOF]\nafm,S48,W1,,,,\n", encoding="utf-8")

    plan = dof_config.auto_configure([tmp_path / "x64"], {}, roms=["rush_le"])
    assert plan.active is False
    assert not plan.columns
    assert ini_path.read_text() == "[Config DOF]\nafm,S48,W1,,,,\n"

    from test_pad1571_cabinet_strips_dof import _data, _tables

    bridge = padcontroller.Bridge()
    bridge.set_game("rush_le")
    bridge._read_cabinet(_tables(tmp_path), kit={}, dof_dirs=[tmp_path / "x64"])
    assert bridge._cab_strip_events(_data(padcontroller, {(2, 1): 255})) == ()


def test_auto_mode_ignores_stale_manual_event_and_handles_write_errors(tmp_path, monkeypatch):
    from test_pad1571_cabinet_strips_dof import _tables

    # Stale manual dof_strips=200 in kit while mode is explicitly "auto", with no DOF files present.
    stale_kit = padcabinet.set_strip_mode(padcabinet.update({}, dof_strips=200, strip_parts=4), "auto")
    bridge = padcontroller.Bridge()
    bridge.set_game("rush_le")
    bridge._read_cabinet(_tables(tmp_path), kit=stale_kit, dof_dirs=[tmp_path / "empty_dof"])
    assert bridge.cab["dof_strips"] == 0

    # Read-only / permission failure when syncing INI preserves cabinet_info and reports cleanly.
    outputs_xml = (
        "<LedWizEquivalentOutput><OutputName>PF Left</OutputName><LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "<LedWizEquivalentOutput><OutputName>PF Right</OutputName><LedWizEquivalentOutputNumber>4</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
    )
    _write_dof_setup(tmp_path, ini_text="[Config DOF]\nafm,S1,S2\n", outputs_xml=outputs_xml)

    def deny(*_args, **_kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(dof_config, "sync_ini_columns", deny)
    plan = dof_config.auto_configure([tmp_path / "x64"], {}, roms=["rush_le"])
    assert plan.cabinet_info is not None
    assert plan.active is False
    assert "could not write DOF INI" in plan.status


def test_clean_10_9_libdof_directoutputconfig_layout_and_dofpath(tmp_path, monkeypatch):
    from spike2_vpx import cabinet

    vpx_dir = tmp_path / "VPX109"
    (vpx_dir / "plugins" / "dof").mkdir(parents=True)
    (vpx_dir / "plugins" / "b2s").mkdir(parents=True)
    (vpx_dir / "plugins" / "dof" / "dof64.dll").write_bytes(b"")
    (vpx_dir / "plugins" / "b2s" / "plugin-b2s64.dll").write_bytes(b"")

    appdata = tmp_path / "AppData"
    ini_109 = appdata / "VPinballX" / "10.9" / "VPinballX.ini"
    dof_base = tmp_path / "CustomDofBase"
    dof_cfg = dof_base / "directoutputconfig"
    dof_cfg.mkdir(parents=True)
    ini_109.parent.mkdir(parents=True)
    ini_109.write_text(
        f"[Plugin.DOF]\nEnable = 1\nDOFPath = {dof_base}\n[Plugin.B2S]\nEnable = 1\n",
        encoding="utf-8",
    )
    (dof_cfg / "GlobalConfig_B2SServer.xml").write_text(
        "<GlobalConfig><CabinetConfigFilePattern>{GlobalConfigDir}\\Cabinet.xml</CabinetConfigFilePattern></GlobalConfig>",
        encoding="utf-8",
    )
    (dof_cfg / "Cabinet.xml").write_text(
        "<Cabinet>"
        "<OutputControllers><TeensyStripController><Name>Teensy</Name></TeensyStripController></OutputControllers>"
        "<Toys>"
        "<LedStrip><Name>PF Left</Name><OutputControllerName>Teensy</OutputControllerName><Width>1</Width><Height>48</Height></LedStrip>"
        "<LedStrip><Name>PF Right</Name><OutputControllerName>Teensy</OutputControllerName><Width>1</Width><Height>48</Height></LedStrip>"
        "<LedWizEquivalent><Name>LWE 30</Name><LedWizNumber>30</LedWizNumber><Outputs>"
        "<LedWizEquivalentOutput><OutputName>PF Left</OutputName><LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "<LedWizEquivalentOutput><OutputName>PF Right</OutputName><LedWizEquivalentOutputNumber>4</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "</Outputs></LedWizEquivalent></Toys></Cabinet>",
        encoding="utf-8",
    )
    ini_file = dof_cfg / "directoutputconfig30.ini"
    ini_file.write_text("[Config DOF]\nafm,S1,S2\n", encoding="utf-8")

    local_data = tmp_path / "Spike2VpxData"
    local_data.mkdir()
    (local_data / "setup.json").write_text(
        f'{{"vpx_exe": "{(vpx_dir / "VPinballX_BGFX64.exe").as_posix()}"}}',
        encoding="utf-8",
    )
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(padcontroller.padlaunch, "DATA_ROOT", str(local_data))
    monkeypatch.setattr(padcontroller.padlaunch, "kit_load", lambda: {})

    dirs = padcontroller._dof_dirs()
    assert str(dof_base) == dirs[0]
    assert padcontroller.libdof_dll_candidates(dirs) == [str(vpx_dir / "plugins" / "dof" / "dof64.dll")]
    assert padcontroller.libdof_base_dir(dirs) == str(dof_base)
    assert cabinet.backglass_available() is True

    plan = dof_config.auto_configure(dirs, {}, roms=["rush_le"])
    assert plan.active is True and plan.base == 200 and plan.parts == 24
    rows = {rom: cells for _idx, rom, cells in dof_config.parse_ini(ini_file).rows}
    lines = padcabinet.strip_dof_lines(200, 24)
    assert rows["rush_le"] == [lines["left"], lines["right"]]


def test_libdof_live_if_vpx109_present(tmp_path):
    real_dll = Path(r"D:\VPX 10.9\plugins\dof\dof64.dll")
    if not real_dll.is_file():
        import pytest
        pytest.skip("VPX 10.9 dof64.dll not present on this machine")
    base = tmp_path / "vpx109"
    cfg = base / "directoutputconfig"
    cfg.mkdir(parents=True)
    log_file = tmp_path / "libdof-test.log"
    (cfg / "GlobalConfig_B2SServer.xml").write_text(
        f"<GlobalConfig><LogFilePattern>{log_file}</LogFilePattern><EnableLogging>true</EnableLogging></GlobalConfig>",
        encoding="utf-8",
    )
    proc = padcontroller._LibDofProcess(str(real_dll), str(base))
    proc.Init("B2SServer", "test.vpx", "godzilla")
    try:
        proc.UpdateTableElement("E", 200, 255)
        proc.UpdateTableElement("E", 200, 0)
    finally:
        proc.Finish()
    assert log_file.is_file() and "libdof" in log_file.read_text(encoding="utf-8", errors="replace")







def test_native_speaker_sync_uses_source_and_leaves_the_matrix_on_ordinary_dof(tmp_path):
    outputs = ''.join(
        f"<LedWizEquivalentOutput><OutputName>{name}</OutputName>"
        f"<LedWizEquivalentOutputNumber>{number}</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        for name, number in (("PF Back", 1), ("PF Left", 4), ("PF Right", 7), ("Speaker Rings", 10))
    )
    matrix_effect = "S2 Blue AW100 AH100"
    speaker_effect = "ON Red AW100 AH100"
    original = f"[Config DOF]\ntestgame,{matrix_effect},0,0,{speaker_effect}\n"
    ini = _write_dof_setup(tmp_path, ini_text=original, outputs_xml=outputs)
    cabinet = ini.parent.parent / "Cabinet.xml"
    cabinet.write_text(cabinet.read_text().replace(
        "<LedWizEquivalent>", "<LedStrip><Name>Speaker Rings</Name></LedStrip><LedWizEquivalent>"
    ), encoding="utf-8")
    options = dict(roms=["testgame"], allowed_write_root=tmp_path)
    source_missing = dof_config.auto_configure([tmp_path / "x64"], {}, **options)
    assert source_missing.summary_base == 0
    initial_cells = dof_config.parse_ini(ini).rows[0][2]
    generated = padcabinet.strip_dof_lines(source_missing.base, source_missing.parts)
    assert initial_cells == [matrix_effect, generated["left"], generated["right"], speaker_effect]
    # A stale beta matrix rule must not receive the new speaker event range.
    old_summary = source_missing.base + 384
    ini.write_text(ini.read_text().replace(matrix_effect, padcabinet.single_strip_dof_line(old_summary)),
                   encoding="utf-8")
    plan = dof_config.auto_configure([tmp_path / "x64"], {}, speaker_source=True, **options)
    assert plan.summary_base > 0
    current = dof_config.parse_ini(ini).rows[0][2]
    assert current[0] == matrix_effect
    assert current[3] == padcabinet.single_strip_dof_line(plan.summary_base)
    assert dof_config.prepared_expression_plan(plan)[3] == "speakers"
    assert dof_config.parse_ini(ini.with_name(ini.name + ".before-speakers.bak")).rows[0][2][3] == speaker_effect
    synchronized = ini.read_bytes()
    dof_config.auto_configure([tmp_path / "x64"], {}, **options)
    assert ini.read_bytes() == synchronized

    # Opt-in speaker rule preservation keeps custom speaker rules ahead of Expression Lighting.
    ini.write_text(f"[Config DOF]\ntestgame,{matrix_effect},0,0,{speaker_effect}\n", encoding="utf-8")
    preserved = dof_config.auto_configure(
        [tmp_path / "x64"], {}, speaker_source=True, preserve_speaker_rules=True, **options
    )
    assert preserved.summary_base > 0
    cells_after = dof_config.parse_ini(ini).rows[0][2]
    assert cells_after[3] == f"{speaker_effect}/{padcabinet.single_strip_dof_line(preserved.summary_base)}"


def test_dof_page_saves_expression_brightness_and_toggles_visibility(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from spike2_vpx import dof

    kit_state = {}
    monkeypatch.setattr(dof.padlaunch, "kit_load", lambda: dict(kit_state))
    monkeypatch.setattr(dof.padlaunch, "kit_save", lambda data: kit_state.clear() or kit_state.update(data))
    monkeypatch.setattr(dof.padcontroller, "_dof_dirs", lambda: [tmp_path / "x64"])
    monkeypatch.setattr(dof.padcontroller, "dof_dll_candidates", lambda _dirs: [])

    try:
        root = tk.Tk()
    except tk.TclError:
        import pytest
        pytest.skip("Tcl/Tk unavailable")
    try:
        root.withdraw()
        page = dof.DofPage(root, ttk.Frame(root))
        assert page.strip_brightness_var.get() == "100"
        assert page.speaker_brightness_var.get() == "25"
        assert page.brightness_frame.winfo_manager() != ""

        page.speaker_brightness_var.set("40")
        page.strip_brightness_var.set("75")
        page.save_brightness()
        assert padcabinet.expression_brightness(kit_state) == (75, 40)

        page.mode_label.set("Off")
        page.mode_changed()
        assert page.brightness_frame.winfo_manager() == ""
        assert padcabinet.expression_brightness(kit_state) == (75, 40)
    finally:
        root.destroy()
