"""Comprehensive automated tests for VPX 10.9 native DOF discovery, migration, ownership, and UI."""

from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
for _p in (str(ROOT), str(VPX)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import padcabinet  # noqa: E402
import padcontroller  # noqa: E402
import padvpx  # noqa: E402
import play_spike2  # noqa: E402
import spike2_vpx_setup as setup_mod  # noqa: E402
import spike2_vpx_uninstall as uninstall_mod  # noqa: E402
from spike2_vpx import dof_config, dof_migration, support  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_fake_vpx_10_9(folder: Path, *, with_dof_plugin=True, missing_deps=(), with_b2s=True):
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / "VPinballX_BGFX64.exe"
    headers = bytearray(80)
    headers[:2] = b"MZ"
    struct.pack_into("<I4sH", headers, 60, 64, b"PE\0\0", 0x8664)
    exe.write_bytes(headers)
    if with_dof_plugin:
        dof_dir = folder / "plugins" / "dof"
        dof_dir.mkdir(parents=True, exist_ok=True)
        (dof_dir / "plugin.cfg").write_text('[configuration]\nid = "DOF"\n', encoding="utf-8")
        (dof_dir / "plugin-dof64.dll").write_bytes(b"plugin")
        (dof_dir / "dof64.dll").write_bytes(b"libdof")
        for dep in dof_migration.LIBDOF_DEPENDENCY_DLLS:
            if dep not in missing_deps:
                (dof_dir / dep).write_bytes(b"dep")
    if with_b2s:
        b2s_dir = folder / "plugins" / "b2s"
        b2s_dir.mkdir(parents=True, exist_ok=True)
        (b2s_dir / "plugin-b2s64.dll").write_bytes(b"b2s")
    return exe


def _write_legacy_dof(
    root: Path,
    *,
    config_subdir="Config",
    cabinet_filename="Cabinet.xml",
    use_plural_cabinet_pattern=False,
    ini_subdir=None,
    controllers_xml=None,
    extra_ini_files=None,
    with_shapes=True,
    external_shape_png: Path | None = None,
    with_table_mappings=True,
    with_com_dll=True,
    bom=True,
    crlf=True,
):
    cfg = root / config_subdir if config_subdir else root
    cfg.mkdir(parents=True, exist_ok=True)
    ini_dir = (cfg / ini_subdir) if ini_subdir else cfg
    ini_dir.mkdir(parents=True, exist_ok=True)
    nl = "\r\n" if crlf else "\n"
    enc = "utf-8-sig" if bom else "utf-8"

    if controllers_xml is None:
        controllers_xml = (
            "<Pinscape><Name>Main Pinscape</Name><Number>1</Number></Pinscape>"
            "<TeensyStripController><Name>Teensy</Name><ComPortName>COM5</ComPortName></TeensyStripController>"
        )

    cab_xml = (
        f'<?xml version="1.0" encoding="utf-8"?>{nl}'
        f'<Cabinet xmlns="urn:dof">{nl}'
        f"  <OutputControllers>{controllers_xml}</OutputControllers>{nl}"
        f"  <Toys>{nl}"
        f"    <LedStrip><Name>PF Left</Name><OutputControllerName>Teensy</OutputControllerName>"
        f"<Width>1</Width><Height>48</Height></LedStrip>{nl}"
        f"    <LedStrip><Name>PF Right</Name><OutputControllerName>Teensy</OutputControllerName>"
        f"<Width>1</Width><Height>48</Height></LedStrip>{nl}"
        f"    <RGBAToy><Name>Undercab</Name><OutputControllerName>Main Pinscape</OutputControllerName></RGBAToy>{nl}"
        f"    <LedWizEquivalent><Name>LWE 30</Name><LedWizNumber>30</LedWizNumber><Outputs>{nl}"
        f"      <LedWizEquivalentOutput><OutputName>PF Left</OutputName>"
        f"<LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>{nl}"
        f"      <LedWizEquivalentOutput><OutputName>PF Right</OutputName>"
        f"<LedWizEquivalentOutputNumber>4</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>{nl}"
        f"    </Outputs></LedWizEquivalent>{nl}"
        f"    <LedWizEquivalent><Name>LWE 51</Name><LedWizNumber>51</LedWizNumber><Outputs>{nl}"
        f"      <LedWizEquivalentOutput><OutputName>Undercab</OutputName>"
        f"<LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>{nl}"
        f"    </Outputs></LedWizEquivalent>{nl}"
        f"  </Toys>{nl}"
        f"</Cabinet>{nl}"
    )
    (cfg / cabinet_filename).write_bytes(cab_xml.encode(enc))

    cab_block = (
        f"<CabinetConfigFilePatterns><FilePattern>{{GlobalConfigDir}}\\{cabinet_filename}</FilePattern></CabinetConfigFilePatterns>"
        if use_plural_cabinet_pattern
        else f"<CabinetConfigFilePattern>{{GlobalConfigDir}}\\{cabinet_filename}</CabinetConfigFilePattern>"
    )
    global_xml = (
        f'<?xml version="1.0" encoding="utf-8"?>{nl}'
        f"<GlobalConfig>{nl}"
        f"  <LedWizDefaultMinCommandIntervalMs>15</LedWizDefaultMinCommandIntervalMs>{nl}"
        f"  <IniFilesPath>{ini_dir}</IniFilesPath>{nl}"
        f"  {cab_block}{nl}"
        f"  <LogFilePattern>{root / 'DirectOutput.log'}</LogFilePattern>{nl}"
        f"  <EnableLogging>true</EnableLogging>{nl}"
        f"</GlobalConfig>{nl}"
    )
    (cfg / "GlobalConfig_B2SServer.xml").write_bytes(global_xml.encode(enc))

    ini30 = (
        f"[Colors DOF]{nl}Red=#FF0000{nl}{nl}"
        f"[Config DOF]{nl}"
        f"afm,S1 Red AW100 AH100,E250 Blue AW100 AH100{nl}"
        f"godzilla,,{nl}"
    )
    (ini_dir / "directoutputconfig30.ini").write_bytes(ini30.encode(enc))
    ini51 = f"[Config DOF]{nl}afm,S48{nl}"
    (ini_dir / "directoutputconfig51.ini").write_bytes(ini51.encode(enc))
    for name, body in (extra_ini_files or {}).items():
        (ini_dir / name).write_bytes(body.encode(enc))

    if with_table_mappings:
        (ini_dir / "tablemappings.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?><TableNameMappings />', encoding="utf-8"
        )
    if with_shapes:
        png_target = external_shape_png if external_shape_png is not None else (ini_dir / "DirectOutputShapes.png")
        png_target.parent.mkdir(parents=True, exist_ok=True)
        png_target.write_bytes(b"\x89PNG\r\n\x1a\nFAKEPNG")
        shapes_xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            f"<DirectOutputShapes><BitmapFilePattern>{png_target}</BitmapFilePattern></DirectOutputShapes>"
        )
        (ini_dir / "DirectOutputShapes.xml").write_text(shapes_xml, encoding="utf-8")

    if with_com_dll:
        (root / "x64").mkdir(exist_ok=True)
        (root / "x64" / "DirectOutputComObject.dll").write_bytes(b"MZ")
        (root / "DirectOutput.log").write_text("legacy log", encoding="utf-8")
        (root / "DirectOutputInstaller.exe").write_bytes(b"MZ")

    return cfg, ini_dir


# ----------------------------------------------------------------- Discovery


def test_discovery_clean_vpx_10_9_and_legacy_prompt(tmp_path):
    vpx_dir = tmp_path / "Pinball's Café 10.9"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    legacy_root = tmp_path / "LegacyDirectOutput"
    _write_legacy_dof(legacy_root)

    assessment = dof_migration.assess_dof_setup(
        {"vpx_exe": str(exe), "vpx_dir": str(vpx_dir)},
        vpx_exe=exe,
        appdata=appdata,
        extra_legacy_dirs=(legacy_root,),
        include_system_probes=False,
    )
    assert assessment.state == "Legacy DOF detected"
    assert "without modifying your current VPX 10.8 installation" in assessment.detail
    assert assessment.action == "import_dof"
    assert assessment.vpx_context.native_plugin_available is True
    assert assessment.vpx_context.libdof_available is True
    assert assessment.vpx_context.native_config_state == "missing"
    assert len(assessment.legacy_sources) == 1
    assert assessment.legacy_sources[0].cabinet_path.name == "Cabinet.xml"


def test_discovery_portable_ini_cli_override_dofpath_and_conflicts(tmp_path):
    vpx_dir = tmp_path / "VPX109Portable"
    exe = _write_fake_vpx_10_9(vpx_dir, missing_deps=("hidapi64.dll",))
    appdata = tmp_path / "AppData"

    # Portable INI beside exe
    portable_ini = vpx_dir / "VPinballX.ini"
    custom_base = tmp_path / "CustomDofBase"
    (custom_base / "directoutputconfig").mkdir(parents=True)
    portable_ini.write_text(
        f"[Plugin.DOF]\nEnable = 1\nDOFPath = {custom_base / 'directoutputconfig'}\n"
        "[Plugin.B2S]\nEnable = 1\n[Plugin.B2SLegacy]\nEnable = 1\n",
        encoding="utf-8",
    )
    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    assert ctx.ini_source == "portable"
    assert ctx.ini_path == portable_ini
    assert ctx.missing_libdof_deps == ("hidapi64.dll",)
    assert ctx.libdof_available is False
    # Accidental nested directoutputconfig path normalized to parent AND flagged as conflict
    assert ctx.effective_base_dir == custom_base
    assert ctx.native_config_state == "conflict"
    assert any("directoutputconfig\\directoutputconfig" in issue for issue in ctx.native_config_issues)
    assert any("B2SLegacy" in issue for issue in ctx.native_config_issues)

    # Explicit -Ini CLI override wins over both appdata and portable
    override_ini = tmp_path / "Override.ini"
    override_ini.write_text(f"[Plugin.DOF]\nEnable = 1\nDOFPath = {custom_base}\n", encoding="utf-8")
    ctx_cli = dof_migration.resolve_vpx_10_9_context(
        exe, vpx_arguments=f'-Ini "{override_ini}" -Minimized', appdata=appdata
    )
    assert ctx_cli.ini_source == "cli_override"
    assert ctx_cli.ini_path == override_ini
    assert ctx_cli.effective_base_dir == custom_base


def test_selected_vpx_exe_takes_precedence_over_other_installs(tmp_path, monkeypatch):
    selected_dir = tmp_path / "Selected109"
    other_dir = tmp_path / "Other109"
    exe = _write_fake_vpx_10_9(selected_dir)
    _write_fake_vpx_10_9(other_dir)
    data = tmp_path / "Spike2Data"
    data.mkdir()
    (data / "setup.json").write_text(
        json.dumps({"vpx_exe": str(exe), "vpx_dir": str(selected_dir)}), encoding="utf-8"
    )
    monkeypatch.setattr(padcontroller.padlaunch, "DATA_ROOT", str(data))
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))

    vpx_dirs, _ini, _en, _path, _b2s = padcontroller._vpx_10_9_info()
    assert vpx_dirs == [os.path.normpath(str(selected_dir))]
    dlls = padcontroller.libdof_dll_candidates()
    assert dlls == [str(selected_dir / "plugins" / "dof" / "dof64.dll")]


def test_discovery_multiple_legacy_sources_and_nonstandard_paths(tmp_path):
    legacy_a = tmp_path / "D_Drive" / "DirectOutput"
    legacy_b = tmp_path / "User's Cabinet" / "DirectOutput"
    _write_legacy_dof(legacy_a, cabinet_filename="MainCab.xml")
    _write_legacy_dof(legacy_b, config_subdir="Config", ini_subdir="Inis")

    found = dof_migration.discover_legacy_dof(
        extra_dirs=(legacy_a, legacy_b),
        include_system_probes=False,
    )
    assert len(found) == 2
    assert {src.cabinet_path.name for src in found} == {"MainCab.xml", "Cabinet.xml"}


# ----------------------------------------------------------- Migration Engine


def test_full_migration_isolated_normalizes_xml_preserves_ini_and_leaves_10_8_untouched(tmp_path):
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"

    # Existing VPX 10.8 INI (must NEVER be touched)
    ini_108 = appdata / "VPinballX" / "VPinballX.ini"
    ini_108.parent.mkdir(parents=True)
    ini_108_original = b"[Player]\r\nFullScreen = 1\r\n"
    ini_108.write_bytes(ini_108_original)

    # Existing VPX 10.9 INI with PinMAME and Controller DOF prefs + comments
    ini_109 = appdata / "VPinballX" / "10.9" / "VPinballX.ini"
    ini_109.parent.mkdir(parents=True)
    ini_109.write_bytes(
        b"\xef\xbb\xbf; User VPX 10.9 config\r\n"
        b"[Plugin.PinMAME]\r\nEnable = 1\r\n"
        b"[Controller]\r\nDOFContactors = 2\r\nDOFShaker = 1\r\nDOFFlippers = 2\r\n"
    )

    # Legacy DOF with plural CabinetConfigFilePatterns, custom cabinet name, external PNG asset, BOM+CRLF
    legacy_root = tmp_path / "Legacy108DOF"
    ext_png = tmp_path / "SharedAssets" / "CustomShapes.png"
    legacy_cfg, legacy_ini_dir = _write_legacy_dof(
        legacy_root,
        cabinet_filename="My PinCab.xml",
        use_plural_cabinet_pattern=True,
        ini_subdir="SubInis",
        external_shape_png=ext_png,
        bom=True,
        crlf=True,
    )

    # Snapshot every file in legacy_root and ini_108 before migration
    legacy_hashes_before = {p: _sha256(p) for p in legacy_root.rglob("*") if p.is_file()}

    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    sources = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)
    assert len(sources) == 1

    plan = dof_migration.build_migration_plan(sources[0], ctx, mode="import")
    assert plan.can_apply
    assert plan.ini_changes == {"Plugin.DOF": {"Enable": "1", "DOFPath": ""}}
    # Binaries/logs/installers excluded
    planned_names = {op.relative_name.casefold() for op in plan.operations}
    assert "directoutputcomobject.dll" not in planned_names
    assert "directoutput.log" not in planned_names
    assert "directoutputinstaller.exe" not in planned_names
    assert "customshapes.png" in planned_names
    assert "my pincab.xml" in planned_names
    assert "directoutputconfig30.ini" in planned_names
    assert "directoutputconfig51.ini" in planned_names
    assert "tablemappings.xml" in planned_names

    result = dof_migration.execute_migration(plan)
    assert result.success and not result.already_up_to_date
    dest_cfg = appdata / "VPinballX" / "10.9" / "directoutputconfig"
    assert (dest_cfg / "My PinCab.xml").is_file()
    assert (dest_cfg / "CustomShapes.png").is_file()
    assert (dest_cfg / "GlobalConfig_B2SServer.xml").is_file()
    assert (dest_cfg / dof_migration.MANIFEST_NAME).is_file()

    # GlobalConfig normalized for libdof: singular CabinetConfigFilePattern, empty IniFilesPath, isolated log path
    groot = dof_migration.safe_xml_parse(dest_cfg / "GlobalConfig_B2SServer.xml")
    assert groot.findtext("CabinetConfigFilePattern") == r"{GlobalConfigDir}\My PinCab.xml"
    assert (groot.findtext("IniFilesPath") or "").strip() == ""
    assert groot.findtext("LogFilePattern") == r"{GlobalConfigDir}\DirectOutput.log"
    assert groot.findtext("LedWizDefaultMinCommandIntervalMs") == "15"

    # Shapes XML points to destination asset, not external legacy path
    sroot = dof_migration.safe_xml_parse(dest_cfg / "DirectOutputShapes.xml")
    assert sroot.findtext("BitmapFilePattern") == r"{GlobalConfigDir}\CustomShapes.png"

    # Encoding (BOM) and CRLF preserved on migrated INI
    migrated_ini_raw = (dest_cfg / "directoutputconfig30.ini").read_bytes()
    assert migrated_ini_raw.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in migrated_ini_raw

    # VPX 10.9 INI preserves comments, PinMAME, Controller DOF preferences, BOM & CRLF
    ini_109_raw = ini_109.read_bytes()
    assert ini_109_raw.startswith(b"\xef\xbb\xbf")
    assert b"; User VPX 10.9 config\r\n" in ini_109_raw
    assert padvpx.vpx_ini_get(("Enable", "DOFPath"), section="Plugin.DOF", path=str(ini_109)) == {
        "Enable": "1",
        "DOFPath": "",
    }
    assert padvpx.vpx_ini_get(("Enable",), section="Plugin.PinMAME", path=str(ini_109)) == {"Enable": "1"}
    assert padvpx.vpx_ini_get(("DOFContactors", "DOFShaker", "DOFFlippers"), section="Controller", path=str(ini_109)) == {
        "DOFContactors": "2",
        "DOFShaker": "1",
        "DOFFlippers": "2",
    }

    # VPX 10.8 INI and ALL legacy DirectOutput files remain byte-for-byte untouched
    assert ini_108.read_bytes() == ini_108_original
    legacy_hashes_after = {p: _sha256(p) for p in legacy_root.rglob("*") if p.is_file()}
    assert legacy_hashes_after == legacy_hashes_before

    # Idempotency: re-running migration does nothing and reports already_up_to_date
    ctx2 = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    assert ctx2.native_config_state == "valid"
    assert ctx2.previously_migrated is True
    plan2 = dof_migration.build_migration_plan(sources[0], ctx2, mode="import")
    result2 = dof_migration.execute_migration(plan2)
    assert result2.success and result2.already_up_to_date is True
    assert not result2.created_files and not result2.updated_files


def test_migration_refresh_preserves_spike2_expression_lighting_and_repair_fixes_missing(tmp_path):
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    legacy_root = tmp_path / "LegacyDOF"
    _cfg, legacy_ini_dir = _write_legacy_dof(legacy_root)

    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    source = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    dof_migration.execute_migration(dof_migration.build_migration_plan(source, ctx, mode="import"))

    # Run Expression Lighting auto_configure against isolated VPX 10.9 destination
    dest_base = appdata / "VPinballX" / "10.9"
    dest_cfg = dest_base / "directoutputconfig"
    plan_el = dof_config.auto_configure(
        [dest_base], {}, roms=["godzilla", "jaws_le"], allowed_write_root=dest_base
    )
    assert plan_el.active is True
    assert plan_el.base == 300  # skips E250 in afm
    assert plan_el.parts == 24
    # Legacy INI must remain untouched
    assert "jaws_le" not in (legacy_ini_dir / "directoutputconfig30.ini").read_text(encoding="utf-8-sig")

    # Update legacy INI with a new table (metallica) and updated afm rule, then run refresh
    updated_legacy_ini = (
        "[Colors DOF]\r\nRed=#FF0000\r\n\r\n"
        "[Config DOF]\r\n"
        "afm,S1 Green AW100 AH100,E250 Blue AW100 AH100\r\n"
        "godzilla,,\r\n"
        "metallica,S12 Red AW100 AH100,S13 Blue AW100 AH100\r\n"
    )
    (legacy_ini_dir / "directoutputconfig30.ini").write_bytes(updated_legacy_ini.encode("utf-8-sig"))

    ctx_after = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    source_updated = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    refresh_plan = dof_migration.build_migration_plan(source_updated, ctx_after, mode="refresh")
    refresh_result = dof_migration.execute_migration(refresh_plan)
    assert refresh_result.success
    assert set(refresh_result.preserved_spike2_roms) == {"godzilla", "jaws_le"}

    rows = {rom: cells for _i, rom, cells in dof_config.parse_ini(dest_cfg / "directoutputconfig30.ini").rows}
    assert rows["afm"][0] == "S1 Green AW100 AH100"
    assert "metallica" in rows
    lines = padcabinet.strip_dof_lines(300, 24)
    assert rows["godzilla"] == [lines["left"], lines["right"]]
    assert rows["jaws_le"] == [lines["left"], lines["right"]]

    # Repair scenario: delete Cabinet.xml in destination, verify repair restores it without clobbering INI
    (dest_cfg / "Cabinet.xml").unlink()
    ctx_broken = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    assert ctx_broken.native_config_state == "incomplete"
    repair_plan = dof_migration.build_migration_plan(source_updated, ctx_broken, mode="repair")
    ops_by_name = {op.relative_name: op.action for op in repair_plan.operations}
    assert ops_by_name["Cabinet.xml"] == "create"
    assert ops_by_name["directoutputconfig30.ini"] == "keep"
    repair_res = dof_migration.execute_migration(repair_plan)
    assert repair_res.success
    assert (dest_cfg / "Cabinet.xml").is_file()


def test_migration_refuses_custom_overwrite_and_supports_rollback_and_failure_recovery(tmp_path, monkeypatch):
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    legacy_root = tmp_path / "LegacyDOF"
    _write_legacy_dof(legacy_root)

    dest_cfg = appdata / "VPinballX" / "10.9" / "directoutputconfig"
    dest_cfg.mkdir(parents=True)
    custom_cab = dest_cfg / "Cabinet.xml"
    custom_cab_bytes = b"<Cabinet><OutputControllers /><Toys /></Cabinet>"
    custom_cab.write_bytes(custom_cab_bytes)
    unrelated_user_file = dest_cfg / "my_custom_notes.txt"
    unrelated_user_file.write_text("keep me", encoding="utf-8")

    ini_109 = appdata / "VPinballX" / "10.9" / "VPinballX.ini"
    ini_109_before = b"[Player]\r\nFullScreen = 1\r\n"
    ini_109.write_bytes(ini_109_before)

    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    source = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    plan = dof_migration.build_migration_plan(source, ctx, mode="import")
    assert plan.destination_has_custom_files is True

    # Without explicit overwrite approval, execute_migration refuses
    with pytest.raises(ValueError, match="custom native DOF"):
        dof_migration.execute_migration(plan, overwrite_custom=False)

    # Simulate failure mid-migration (during INI update) -> automatic rollback restores previous state
    def fail_ini(*_args, **_kwargs):
        raise OSError("disk write failure")

    monkeypatch.setattr(dof_migration.padvpx, "vpx_ini_set", fail_ini)
    with pytest.raises(OSError, match="disk write failure"):
        dof_migration.execute_migration(plan, overwrite_custom=True)
    assert custom_cab.read_bytes() == custom_cab_bytes
    assert not (dest_cfg / "directoutputconfig30.ini").exists()
    assert ini_109.read_bytes() == ini_109_before
    assert unrelated_user_file.read_text(encoding="utf-8") == "keep me"

    # Now succeed with explicit overwrite, then explicitly roll back
    monkeypatch.undo()
    res = dof_migration.execute_migration(plan, overwrite_custom=True)
    assert res.success
    assert custom_cab.read_bytes() != custom_cab_bytes
    assert (dest_cfg / "directoutputconfig30.ini").is_file()

    rb = dof_migration.rollback_migration(dest_cfg)
    assert rb.success and rb.ini_restored is True
    assert custom_cab.read_bytes() == custom_cab_bytes
    assert not (dest_cfg / "directoutputconfig30.ini").exists()
    assert ini_109.read_bytes() == ini_109_before
    assert unrelated_user_file.read_text(encoding="utf-8") == "keep me"


def test_migration_safety_rejects_overlap_traversal_and_xxe(tmp_path):
    # Reject XXE / DOCTYPE in XML
    bad_xml = tmp_path / "Cabinet.xml"
    bad_xml.write_text('<!DOCTYPE foo [<!ENTITY xxe "bad">]><Cabinet />', encoding="utf-8")
    with pytest.raises(ValueError, match="DOCTYPE"):
        dof_migration.safe_xml_parse(bad_xml)
    with pytest.raises(ValueError, match="DOCTYPE"):
        dof_config.xml_root(bad_xml)

    # Reject path traversal
    with pytest.raises(ValueError, match="Unsafe destination"):
        dof_migration._safe_destination_child(tmp_path / "dest", "../escape.xml")

    # Reject overlapping source and destination
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    overlap_root = appdata / "VPinballX" / "10.9"
    _write_legacy_dof(overlap_root, config_subdir="directoutputconfig")
    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    src = dof_migration.inspect_legacy_source(overlap_root / "directoutputconfig", "test")
    plan = dof_migration.build_migration_plan(src, ctx, mode="import")
    assert not plan.can_apply
    assert any("overlap" in err.lower() for err in plan.blocking_errors)


# --------------------------------------------------- Hardware Compatibility


def test_hardware_compatibility_classification_and_unsupported_fallback(tmp_path):
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    legacy_root = tmp_path / "LegacyHue"
    controllers = (
        "<PinscapePico><Name>Pico</Name></PinscapePico>"
        "<PinOne><Name>MyPinOne</Name><ComPort>COM9</ComPort></PinOne>"
        "<DudesCab><Name>Dude</Name></DudesCab>"
        "<PhilipsHueController><Name>Room Lights</Name></PhilipsHueController>"
        "<CustomMysteryBoard><Name>Mystery</Name></CustomMysteryBoard>"
    )
    _write_legacy_dof(legacy_root, controllers_xml=controllers)
    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    src = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]

    by_type = {e.xml_type: e for e in src.compatibility.entries}
    assert by_type["PinscapePico"].status == "upstream_supported"
    assert by_type["PinOne"].status == "upstream_supported"
    assert "HID" in by_type["PinOne"].note
    assert by_type["DudesCab"].status == "needs_qualification"
    assert by_type["PhilipsHueController"].status == "unsupported"
    assert by_type["CustomMysteryBoard"].status == "unknown"

    # Migrate and verify unsupported controller XML is preserved (not silently deleted)
    dof_migration.execute_migration(dof_migration.build_migration_plan(src, ctx, mode="import"))
    migrated_cab = (appdata / "VPinballX" / "10.9" / "directoutputconfig" / "Cabinet.xml").read_text(encoding="utf-8-sig")
    assert "PhilipsHueController" in migrated_cab

    # Assessment surfaces Hardware compatibility warning and auto runtime chooses legacy DirectOutput
    assessment = dof_migration.assess_dof_setup(
        {"vpx_exe": str(exe), "vpx_dir": str(vpx_dir)},
        vpx_exe=exe,
        appdata=appdata,
        extra_legacy_dirs=(legacy_root,),
        include_system_probes=False,
    )
    assert assessment.state == "Hardware compatibility warning"
    assert assessment.runtime.effective_backend == "legacy_directoutput"


# ------------------------------------------------------- Ownership & Safety


def test_dof_host_never_falls_back_after_partial_init_and_respects_disabled_backend(tmp_path, monkeypatch):
    # Disabled backend never starts worker or opens any hardware
    host_disabled = padcontroller.DofHost("godzilla", "test.vpx", backend="disabled")
    assert host_disabled.up is False
    assert host_disabled.closed is True
    assert host_disabled.finish() is True

    # Native backend failure after Init() attempt must NOT fall back to legacy COM or _DofProcess
    fake_libdof = tmp_path / "dof64.dll"
    fake_libdof.write_bytes(b"libdof")
    legacy_called = Mock(side_effect=AssertionError("Fallback to legacy backend must not occur after Init() attempt"))

    class FailingLibDof:
        def __init__(self, dll, base_dir=""):
            pass

        def Init(self, host, table_file, rom):
            raise RuntimeError("HID device partially opened and failed")

    monkeypatch.setattr(padcontroller, "_LibDofProcess", FailingLibDof)
    monkeypatch.setattr(padcontroller, "libdof_dll_candidates", lambda *_a, **_k: [str(fake_libdof)])
    monkeypatch.setattr(padcontroller, "libdof_base_dir", lambda *_a, **_k: str(tmp_path))
    monkeypatch.setattr(padcontroller.DofHost, "_prefer_libdof", lambda self: True)
    monkeypatch.setattr(padcontroller.DofHost, "_open_legacy", legacy_called)

    host = padcontroller.DofHost("godzilla", "test.vpx", backend="auto")
    assert host.up is False
    assert "HID device partially opened" in host.why
    legacy_called.assert_not_called()


def test_bgfx_launch_ini_disables_plugin_dof_for_session_without_changing_user_ini(tmp_path, monkeypatch):
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    user_ini = appdata / "VPinballX" / "10.9" / "VPinballX.ini"
    user_ini.parent.mkdir(parents=True)
    user_ini.write_text(
        "[Plugin.DOF]\nEnable = 1\nDOFPath = \n[Plugin.B2S]\nEnable = 1\n[Plugin.PinMAME]\nEnable = 1\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("APPDATA", str(appdata))

    with ExitStack() as cleanup:
        session_ini = play_spike2.bgfx_launch_ini(exe, cleanup, disable_b2s=False, native_lcd=True)
        assert session_ini is not None
        assert padvpx.vpx_ini_get(("Enable",), section="Plugin.DOF", path=str(session_ini)) == {"Enable": "0"}
        assert padvpx.vpx_ini_get(("Enable",), section="Plugin.B2S", path=str(session_ini)) == {"Enable": "1"}
        assert padvpx.vpx_ini_get(("Enable",), section="Plugin.PinMAME", path=str(session_ini)) == {"Enable": "1"}
        write_back = play_spike2.keep_vpx_changes(session_ini, user_ini)
        # Simulate user tweaking an unrelated Player key during VPX play
        padvpx.vpx_ini_set({"FullScreen": 1}, section="Player", path=str(session_ini))
        write_back()

    # Permanent user INI keeps Plugin.DOF Enable = 1 for conventional non-SPIKE 2 VPX 10.9 tables!
    assert padvpx.vpx_ini_get(("Enable",), section="Plugin.DOF", path=str(user_ini)) == {"Enable": "1"}
    assert padvpx.vpx_ini_get(("FullScreen",), section="Player", path=str(user_ini)) == {"FullScreen": "1"}


def test_expression_lighting_write_guard_blocks_writes_outside_isolated_root(tmp_path):
    legacy_root = tmp_path / "Legacy108"
    _cfg, legacy_ini_dir = _write_legacy_dof(legacy_root)
    isolated_root = tmp_path / "VPX109Isolated"
    isolated_root.mkdir()

    ini_before = (legacy_ini_dir / "directoutputconfig30.ini").read_bytes()
    plan = dof_config.auto_configure(
        [legacy_root], {}, roms=["godzilla"], sync=True, allowed_write_root=isolated_root
    )
    assert plan.active is False
    assert "outside isolated DOF folder" in plan.status
    assert (legacy_ini_dir / "directoutputconfig30.ini").read_bytes() == ini_before


# ----------------------------------------- Setup, Diagnostics, and Uninstall


def test_setup_dof_optional_backend_persistence_diagnostics_and_uninstall_preserves_dof(tmp_path, monkeypatch):
    data = tmp_path / "Spike2VpxData"
    appdata = tmp_path / "AppData"
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    legacy_root = tmp_path / "LegacyDOF"
    _write_legacy_dof(legacy_root)

    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(setup_mod.padlaunch, "DATA_ROOT", str(data))
    monkeypatch.setattr(setup_mod.padlaunch, "KIT", str(data / "vpx.json"))

    app = setup_mod.Setup(data, log_to_file=False)
    app.settings["vpx_exe"] = str(exe)
    app.settings["vpx_dir"] = str(vpx_dir)
    app.save()

    # Backend preference persists to setup.json and vpx.json
    assert app.set_dof_backend("disabled") == "disabled"
    assert app.dof_backend() == "disabled"
    assert json.loads((data / "vpx.json").read_text(encoding="utf-8"))["dof_backend"] == "disabled"

    check_disabled = app.check_dof()
    assert check_disabled.state == "Disabled / not required"

    # Diagnostics report distinguishes configuration readiness from runtime readiness & redacts paths
    diag = dof_migration.build_dof_diagnostics(app.dof_assessment, redact_paths=True)
    assert "Configuration readiness: Disabled / not required" in diag
    assert "Static configuration checks do not verify physical" in diag
    assert str(vpx_dir) not in diag

    # Migrate DOF into APPDATA\VPinballX\10.9\directoutputconfig, then run uninstall cleanup:
    # user-owned migrated DOF config must survive uninstall completely intact!
    app.set_dof_backend("auto")
    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    src = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    res = dof_migration.execute_migration(dof_migration.build_migration_plan(src, ctx, mode="import"))
    assert res.success

    uninstall_mod.remove_player_files(data)
    assert not (data / "setup.json").exists()
    assert (appdata / "VPinballX" / "10.9" / "directoutputconfig" / "Cabinet.xml").is_file()
    assert (appdata / "VPinballX" / "10.9" / "directoutputconfig" / "directoutputconfig30.ini").is_file()
    assert (appdata / "VPinballX" / "10.9" / "VPinballX.ini").is_file()


def test_support_report_includes_redacted_dof_diagnostics(tmp_path, monkeypatch):
    data = tmp_path / "Spike2Data"
    appdata = tmp_path / "AppData"
    monkeypatch.setenv("APPDATA", str(appdata))
    app = setup_mod.Setup(data, log_to_file=False)
    checks = {
        "runtime": setup_mod.Check("Ready", "OK"),
        "vpx": setup_mod.Check("Missing", "Choose VPX"),
        "controller": setup_mod.Check("Ready", "OK"),
        "dof": setup_mod.Check("Not configured", "Optional"),
    }
    report = support.report(app, checks)
    assert "== DOF Diagnostics" in report
    assert "DOF backend: auto" in report
    assert str(appdata) not in report


def test_support_report_for_10_8_uses_legacy_preferences(tmp_path, monkeypatch):
    appdata = tmp_path / "AppData"
    prefs = appdata / "VPinballX"
    (prefs / "10.9").mkdir(parents=True)
    (prefs / "VPinballX.ini").write_text("[Player]\nDisplay=2\n", encoding="utf-8")
    (prefs / "10.9" / "VPinballX.ini").write_text("[Player]\nDisplay=3\n", encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(dof_migration, "discover_legacy_dof", lambda **_kwargs: ())
    app = setup_mod.Setup(tmp_path / "Spike2Data", log_to_file=False)
    exe = tmp_path / "VPinballX64.exe"
    monkeypatch.setattr(app, "vpx_executable", lambda vr=False: exe)
    monkeypatch.setattr(setup_mod.vpxsetup, "legacy_native_player_supported", lambda _: True)
    app.settings["dof_backend"] = "native"

    report = support.report(app, {})
    assert "Stern LCD: separate Windows window" in report
    assert "DOF backend: native" in report
    assert "[Player] Display = 2" in report
    assert "[Player] Display = 3" not in report
    assert "Selected 10.8 player:" in report


def test_switching_both_players_keeps_legacy_directoutput(tmp_path, monkeypatch):
    native = _write_fake_vpx_10_9(tmp_path / "VPX109", with_dof_plugin=False)
    legacy_player = tmp_path / "VPinballX64.exe"
    legacy_player.write_bytes(native.read_bytes())
    legacy_root = tmp_path / "DirectOutput"
    _write_legacy_dof(legacy_root)
    data = tmp_path / "Spike2Data"
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    monkeypatch.setattr(padcontroller.padlaunch, "DATA_ROOT", str(data))
    monkeypatch.setattr(padcontroller.padlaunch, "KIT", str(data / "vpx.json"))
    monkeypatch.setattr(dof_migration, "_registry_legacy_candidates", lambda: ([(legacy_root, "DirectOutput")], True))
    monkeypatch.setattr(dof_migration, "_conventional_legacy_candidates", lambda: [])
    monkeypatch.setattr(setup_mod.vpxsetup, "vpx_file_version",
                        lambda path: (10, 8, 0, 2051) if Path(path) == legacy_player else (10, 9, 0, 7092))
    app = setup_mod.Setup(data, log_to_file=False)
    app.set_dof_backend("legacy")
    open_legacy = Mock()
    monkeypatch.setattr(padcontroller.DofHost, "_open_legacy", open_legacy)

    for player in (legacy_player, native, legacy_player):
        app.choose_vpx(player)
        app.check_dof()
        assert app.dof_assessment.runtime.effective_backend == "legacy_directoutput"
        assert app.dof_assessment.runtime.active_config_dirs == (legacy_root,)
        host = padcontroller.DofHost.__new__(padcontroller.DofHost)
        host._backend = padcontroller._dof_backend_preference()
        assert host._open("Table.vpx", "game") is open_legacy.return_value
    assert app.dof_backend() == "legacy"
    assert open_legacy.call_count == 3


def test_migrated_config_boots_real_libdof_while_switching_both_players(tmp_path, monkeypatch):
    real_dll = Path(r"D:\VPX 10.9\plugins\dof\dof64.dll")
    if not real_dll.is_file():
        pytest.skip("VPX 10.9 build 7092 dof64.dll not present on this machine")
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    legacy_root = tmp_path / "Legacy108"
    _write_legacy_dof(
        legacy_root,
        cabinet_filename="VirtualCab.xml",
        use_plural_cabinet_pattern=True,
        controllers_xml="<NullOutputController><Name>Virtual Null</Name></NullOutputController>",
        with_com_dll=False,
    )
    legacy_log = legacy_root / "DirectOutput.log"
    assert not legacy_log.exists()

    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    src = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    res = dof_migration.execute_migration(dof_migration.build_migration_plan(src, ctx, mode="import"))
    assert res.success

    legacy_exe = tmp_path / "VPX108" / "VPinballX64.exe"
    legacy_exe.parent.mkdir()
    legacy_exe.write_bytes(exe.read_bytes())
    # Resolve the real library through the normal discovery path.
    for dependency in real_dll.parent.glob("*.dll"):
        (exe.parent / "plugins" / "dof" / dependency.name).write_bytes(dependency.read_bytes())
    data = tmp_path / "Spike2Data"
    app = setup_mod.Setup(data, log_to_file=False)
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(padcontroller.padlaunch, "DATA_ROOT", str(data))
    monkeypatch.setattr(padcontroller.padlaunch, "KIT", str(data / "vpx.json"))
    monkeypatch.setattr(dof_migration, "_registry_legacy_candidates", lambda: ([], False))
    monkeypatch.setattr(dof_migration, "_conventional_legacy_candidates", lambda: [])
    monkeypatch.setattr(setup_mod.vpxsetup, "vpx_file_version",
                        lambda path: (10, 8, 0, 2051) if Path(path) == legacy_exe else (10, 9, 0, 7092))

    dest_log = res.dest_config_dir / "DirectOutput.log"
    for player in (exe, legacy_exe, exe):
        app.choose_vpx(player)
        assert app.check_dof().state == "Ready — native DOF"
        assert app.dof_assessment.vpx_context.vpx_exe == exe
        assert app.dof_assessment.runtime.active_config_dirs == (res.dest_base_dir,)
        assert padcontroller.libdof_dll_candidates()[0] == str(exe.parent / "plugins" / "dof" / "dof64.dll")
        assert padcontroller.libdof_base_dir() == str(res.dest_base_dir)
        host = padcontroller.DofHost("godzilla", str(tmp_path / "godzilla.vpx"))
        try:
            assert host.up and "libdof" in host.how, host.why
            host.send("E", 200, 255)
            host.send("E", 200, 0)
        finally:
            assert host.finish()
    assert app.dof_backend() == "auto"
    assert dest_log.is_file()
    log_text = dest_log.read_text(encoding="utf-8", errors="replace")
    assert "libdof" in log_text
    assert "VirtualCab.xml" in log_text
    assert not legacy_log.exists()


def test_dof_page_backend_persistence_and_optional_setup_readiness(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from spike2_vpx import dof

    data = tmp_path / "Spike2Data"
    appdata = tmp_path / "AppData"
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)

    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(setup_mod.padlaunch, "DATA_ROOT", str(data))
    monkeypatch.setattr(setup_mod.padlaunch, "KIT", str(data / "vpx.json"))
    monkeypatch.setattr(dof_migration, "_registry_legacy_candidates", lambda: ([], False))
    monkeypatch.setattr(dof_migration, "_conventional_legacy_candidates", lambda: [])

    app = setup_mod.Setup(data, log_to_file=False)
    app.settings["vpx_exe"] = str(exe)
    app.settings["vpx_dir"] = str(vpx_dir)
    app.save()

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tcl/Tk unavailable")
    try:
        root.withdraw()
        frame = ttk.Frame(root)
        changed = []
        page = dof.DofPage(root, frame, setup=app, on_changed=lambda: changed.append(True))
        page.refresh(scan=True)
        assert page.assessment is not None
        assert page.assessment.state == "Native DOF plugin detected"
        page.backend_label.set(dof._BACKEND_LABELS["disabled"])
        monkeypatch.setattr(page, "refresh_async", lambda scan=True: page.refresh(scan=scan))
        page.backend_changed()
        assert app.dof_backend() == "disabled"
        assert changed == [True]
        assert page.assessment.state == "Disabled / not required"
    finally:
        root.destroy()


def test_review_regressions_xml_encodings_repair_rollback_deps_and_portable_runtime(tmp_path, monkeypatch):
    vpx_dir = tmp_path / "VPX109Portable"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    data = tmp_path / "Spike2Data"
    data.mkdir()

    # Portable INI beside exe, no %APPDATA%\VPinballX\10.9\VPinballX.ini yet
    portable_ini = vpx_dir / "VPinballX.ini"
    portable_ini.write_text("[Player]\r\nFullScreen = 1\r\n", encoding="utf-8")

    # 1. UTF-16 GlobalConfig + relative subdirectory shape path + Windows-1252 Cabinet name
    legacy_root = tmp_path / "LegacyUTF16"
    cfg, ini_dir = _write_legacy_dof(legacy_root, cabinet_filename="CaféCab.xml", with_shapes=False)
    shapes_sub = ini_dir / "Shapes"
    shapes_sub.mkdir()
    (shapes_sub / "Custom.png").write_bytes(b"\x89PNG\r\n\x1a\nSUB")
    (ini_dir / "DirectOutputShapes.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<DirectOutputShapes><BitmapFilePattern>Shapes\\Custom.png</BitmapFilePattern></DirectOutputShapes>",
        encoding="utf-8",
    )
    utf16_global = (
        '<?xml version="1.0" encoding="utf-16"?>\r\n'
        "<GlobalConfig>\r\n"
        f"  <IniFilesPath>{ini_dir}</IniFilesPath>\r\n"
        "  <CabinetConfigFilePattern>{GlobalConfigDir}\\CaféCab.xml</CabinetConfigFilePattern>\r\n"
        "</GlobalConfig>\r\n"
    ).encode("utf-16")
    (cfg / "GlobalConfig_B2SServer.xml").write_bytes(utf16_global)

    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    assert ctx.ini_source == "portable"
    src = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    res = dof_migration.execute_migration(dof_migration.build_migration_plan(src, ctx, mode="import"))
    assert res.success
    sroot = dof_migration.safe_xml_parse(res.dest_config_dir / "DirectOutputShapes.xml")
    assert sroot.findtext("BitmapFilePattern") == r"{GlobalConfigDir}\Custom.png"

    # 2. Portable INI runtime alignment: padcontroller finds migrated AppData\VPinballX\10.9
    (data / "setup.json").write_text(
        json.dumps({"vpx_exe": str(exe), "vpx_dir": str(vpx_dir)}), encoding="utf-8"
    )
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(padcontroller.padlaunch, "DATA_ROOT", str(data))
    monkeypatch.setattr(padcontroller.padlaunch, "KIT", str(data / "vpx.json"))
    use_native, base = padcontroller._native_dof_eligible("auto")
    assert use_native is True
    assert Path(base) == appdata / "VPinballX" / "10.9"
    assert Path(padcontroller.libdof_base_dir()) == appdata / "VPinballX" / "10.9"

    # 3. _isolated_dof_dirs() in legacy mode excludes VPX 10.9 native base dir
    (data / "setup.json").write_text(
        json.dumps({"vpx_exe": str(exe), "vpx_dir": str(vpx_dir), "dof_backend": "legacy"}), encoding="utf-8"
    )
    monkeypatch.setattr(padcontroller, "_dof_dirs", lambda: [str(appdata / "VPinballX" / "10.9"), str(legacy_root)])
    legacy_dirs, write_root, sync_ok = padcontroller._isolated_dof_dirs()
    assert legacy_dirs == [str(legacy_root)]
    assert write_root is None and sync_ok is False

    # 4. _inspect_native_config_dir expands {GlobalConfigDir} in IniFilesPath
    gxml = res.dest_config_dir / "GlobalConfig_B2SServer.xml"
    gxml.write_text(
        '<?xml version="1.0" encoding="utf-8"?><GlobalConfig>'
        "<IniFilesPath>{GlobalConfigDir}</IniFilesPath>"
        "<CabinetConfigFilePattern>{GlobalConfigDir}\\CaféCab.xml</CabinetConfigFilePattern>"
        "</GlobalConfig>",
        encoding="utf-8",
    )
    state, issues, _, _ = dof_migration._inspect_native_config_dir(res.dest_config_dir)
    assert state == "valid", issues

    # 5. Repair mode repairs GlobalConfig pointing to a missing cabinet file
    gxml.write_text(
        '<?xml version="1.0" encoding="utf-8"?><GlobalConfig>'
        "<IniFilesPath></IniFilesPath>"
        "<CabinetConfigFilePattern>{GlobalConfigDir}\\MissingOldCab.xml</CabinetConfigFilePattern>"
        "</GlobalConfig>",
        encoding="utf-8",
    )
    ctx_broken = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    assert ctx_broken.native_config_state == "incomplete"
    repair_res = dof_migration.execute_migration(dof_migration.build_migration_plan(src, ctx_broken, mode="repair"))
    assert repair_res.success
    assert dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata).native_config_state == "valid"

    # 6. Missing libdof dependency reports Repair required, not Native configuration missing
    (vpx_dir / "plugins" / "dof" / "hidapi64.dll").unlink()
    assessment = dof_migration.assess_dof_setup(
        {"vpx_exe": str(exe), "vpx_dir": str(vpx_dir)},
        vpx_exe=exe,
        appdata=appdata,
        include_system_probes=False,
    )
    assert assessment.state == "Repair required"
    assert "hidapi64.dll" in assessment.detail


def test_rollback_removes_created_vpx_ini_after_refresh_and_dof_page_never_writes_legacy_when_unavailable(
    tmp_path, monkeypatch
):
    import tkinter as tk
    from tkinter import ttk
    from spike2_vpx import dof

    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    data = tmp_path / "Spike2Data"
    legacy_root = tmp_path / "Legacy108"
    _cfg, legacy_ini_dir = _write_legacy_dof(legacy_root)
    legacy_ini_file = legacy_ini_dir / "directoutputconfig30.ini"
    legacy_before = legacy_ini_file.read_bytes()

    # Rollback removes migration-created VPinballX.ini even after a refresh pass
    ini_109 = appdata / "VPinballX" / "10.9" / "VPinballX.ini"
    assert not ini_109.exists()
    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    src = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    dof_migration.execute_migration(dof_migration.build_migration_plan(src, ctx, mode="import"))
    assert ini_109.is_file()

    # Modify legacy INI slightly and run refresh
    legacy_ini_file.write_bytes(legacy_before + b"metallica,S1,S2\r\n")
    ctx2 = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    src2 = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    dof_migration.execute_migration(dof_migration.build_migration_plan(src2, ctx2, mode="refresh"))

    rb = dof_migration.rollback_migration(appdata / "VPinballX" / "10.9" / "directoutputconfig")
    assert rb.success and rb.ini_restored is True
    assert not ini_109.exists()

    # DofPage.scan() with native backend before migration (unavailable) must NEVER write to legacy INI
    legacy_after_edit = legacy_ini_file.read_bytes()
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(padcontroller.padlaunch, "DATA_ROOT", str(data))
    monkeypatch.setattr(padcontroller.padlaunch, "KIT", str(data / "vpx.json"))
    monkeypatch.setattr(padcontroller, "_dof_dirs", lambda: [str(legacy_root)])
    monkeypatch.setattr(dof_migration, "_registry_legacy_candidates", lambda: ([], False))
    monkeypatch.setattr(dof_migration, "_conventional_legacy_candidates", lambda: [])

    app = setup_mod.Setup(data, log_to_file=False)
    app.settings["vpx_exe"] = str(exe)
    app.settings["vpx_dir"] = str(vpx_dir)
    app.set_dof_backend("native")

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tcl/Tk unavailable")
    try:
        root.withdraw()
        page = dof.DofPage(root, ttk.Frame(root), setup=app)
        page.scan("")  # assessment is None -> must stay read-only
        assert legacy_ini_file.read_bytes() == legacy_after_edit
        page.refresh(scan=True)  # assessment.runtime.effective_backend == "unavailable" -> must not write legacy
        assert page.assessment.runtime.effective_backend == "unavailable"
        assert legacy_ini_file.read_bytes() == legacy_after_edit
    finally:
        root.destroy()


def test_dof_page_exposes_only_active_vpx_version_controls(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from spike2_vpx import dof

    vpx109 = tmp_path / "VPX109"
    exe109 = _write_fake_vpx_10_9(vpx109)
    vpx108 = tmp_path / "VPX108"
    vpx108.mkdir()
    exe108 = vpx108 / "VPinballX64.exe"
    exe108.write_bytes(b"MZ")

    appdata = tmp_path / "AppData"
    data = tmp_path / "Spike2Data"
    legacy_root = tmp_path / "Legacy108"
    _write_legacy_dof(legacy_root)
    opened_folders = []
    monkeypatch.setattr(dof.os, "startfile", opened_folders.append, raising=False)

    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(padcontroller.padlaunch, "DATA_ROOT", str(data))
    monkeypatch.setattr(padcontroller.padlaunch, "KIT", str(data / "vpx.json"))
    monkeypatch.setattr(padcontroller, "_dof_dirs", lambda: [str(legacy_root)])
    monkeypatch.setattr(dof_migration, "_registry_legacy_candidates", lambda: ([], False))
    monkeypatch.setattr(dof_migration, "_conventional_legacy_candidates", lambda: [])
    monkeypatch.setattr(
        dof_migration.vpxsetup,
        "vpx_file_version",
        lambda path: (10, 8, 0, 2051) if path and Path(path) == exe108 else (10, 9, 0, 7092),
    )
    monkeypatch.setattr(
        dof_migration.vpxsetup,
        "vpx_is_bgfx",
        lambda path: bool(path) and Path(path) == exe109,
    )
    monkeypatch.setattr(
        dof_migration.vpxsetup,
        "vpx_player",
        lambda path: {"exe": str(path), "bgfx": Path(path) == exe109, "arch": "x64"}
        if path and Path(path) in (exe108, exe109) else None,
    )

    app = setup_mod.Setup(data, log_to_file=False)
    app.settings["vpx_exe"] = str(exe108)
    app.settings["vpx_dir"] = str(vpx108)
    app.settings["dof_legacy_source"] = str(legacy_root)
    app.set_dof_backend("auto")

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tcl/Tk unavailable")
    try:
        root.withdraw()
        page = dof.DofPage(root, ttk.Frame(root), setup=app)
        page.refresh(scan=True)
        # VPX 10.8 on Legacy DirectOutput hides 10.9 migration and native-only controls.
        assert page.assessment.legacy_player == exe108
        assert page.assessment.runtime.effective_backend == "legacy_directoutput"
        assert page.import_button.winfo_manager() == ""
        assert page.browse_source_button.winfo_manager() == ""
        assert page.repair_button.winfo_manager() == ""
        assert page.rollback_button.winfo_manager() == ""
        assert page.native_options_frame.winfo_manager() == ""
        assert "VPX 10.9 DOF preferences:" not in page.runtime_details.get()
        assert page.replace_button.cget("text") == "Replace existing strip rules"

        # Switching to VPX 10.9 exposes 10.9 migration controls.
        app.settings["vpx_exe"] = str(exe109)
        app.settings["vpx_dir"] = str(vpx109)
        page.refresh(scan=True)
        assert page.assessment.legacy_player is None
        assert page.import_button.winfo_manager() != ""
        assert page.browse_source_button.winfo_manager() != ""
        assert "VPX 10.9 DOF preferences:" in page.runtime_details.get()
        assert page.open_folder_button.instate(["disabled"])
        page.open_folder_button.invoke()
        assert opened_folders == []
        assert page.open_legacy_folder_button.instate(["!disabled"])
        page.open_legacy_folder_button.invoke()
        assert opened_folders == [page.assessment.legacy_sources[0].config_dir]

        # Import legacy config so native_libdof becomes active on VPX 10.9.
        ctx = dof_migration.resolve_vpx_10_9_context(exe109, appdata=appdata)
        src = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
        assert dof_migration.execute_migration(dof_migration.build_migration_plan(src, ctx, mode="import")).success
        page.refresh(scan=True)
        assert page.assessment.runtime.effective_backend == "native_libdof"
        assert page.native_options_frame.winfo_manager() != ""
        assert page.replace_button.cget("text") == "Apply to Native DOF INIs…"
        assert page.approve_legacy_button.winfo_manager() == ""

        app.set_dof_backend("legacy")
        page.refresh(scan=True)
        assert page.assessment.runtime.effective_backend == "legacy_directoutput"
        assert page.open_folder_button.instate(["!disabled"])
        page.open_folder_button.invoke()
        assert page.open_legacy_folder_button.instate(["!disabled"])
        page.open_legacy_folder_button.invoke()
        assert opened_folders == [src.config_dir, ctx.effective_config_dir, src.config_dir]
        app.set_dof_backend("auto")
        page.refresh(scan=True)

        page.stern_dof_var.set(True)
        page.disable_b2s_native_var.set(True)
        page._save_native_options()
        saved = padcontroller.padlaunch.kit_load()
        assert saved["native_stern_dof"] is True
        assert saved["native_dof_disable_b2s"] is True
        assert saved["native_stern_captions"] is False
        assert saved["dof_preserve_speaker_rules"] is False

        # VPX 10.8 borrowing standalone libdof keeps 10.9 migration hidden while exposing Native DOF options.
        app.settings["dof_bgfx_exe"] = str(exe109)
        app.settings["vpx_exe"] = str(exe108)
        app.settings["vpx_dir"] = str(vpx108)
        page.refresh(scan=True)
        assert page.assessment.legacy_player == exe108
        assert page.assessment.runtime.effective_backend == "native_libdof"
        assert page.import_button.winfo_manager() == ""
        assert page.rollback_button.winfo_manager() == ""
        assert page.native_options_frame.winfo_manager() != ""
    finally:
        root.destroy()


