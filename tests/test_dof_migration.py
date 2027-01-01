"""Tests for VPX 10.9 native DOF discovery, migration, readiness, and UI."""

import hashlib
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import spike2_vpx_setup as setup_mod  # noqa: E402
import spike2_vpx_uninstall as uninstall_mod  # noqa: E402
from spike2_vpx import dof_config, dof_migration, support, vpx  # noqa: E402


@pytest.fixture(autouse=True)
def _no_real_dof_probes(tmp_path, monkeypatch):
    """Never read this machine's registry, DirectOutput folders, or VPX preferences."""
    monkeypatch.setattr(dof_migration, "_registry_legacy_candidates", lambda: ([], False))
    monkeypatch.setattr(dof_migration, "_conventional_legacy_candidates", lambda: [])
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))


def _use_build(monkeypatch, build):
    version = None if build is None else (10, 9, 0, build)
    monkeypatch.setattr(dof_migration.vpx, "vpx_file_version", lambda _: version)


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


@pytest.mark.parametrize("dof_path, config_subdir", [
    ("DirectOutput/Config", "Config"),            # DOFPath is the config folder itself
    ("DirectOutput", "Config"),                   # DOFPath is the DirectOutput folder
    ("DirectOutput/directoutputconfig", "directoutputconfig"),
])
def test_dofpath_layouts_libdof_accepts_are_the_active_config(tmp_path, monkeypatch, dof_path, config_subdir):
    _use_build(monkeypatch, 7339)
    exe = _write_fake_vpx_10_9(tmp_path / "vpx")
    root = tmp_path / "DirectOutput"
    cfg, _ = _write_legacy_dof(root, config_subdir=config_subdir)
    ini = tmp_path / "vpx" / "VPinballX.ini"
    ini.write_text(f"[Plugin.DOF]\nEnable = 1\nDOFPath = {tmp_path / dof_path}\n", encoding="utf-8")

    assessment = dof_migration.assess_dof_setup(
        {"dof_legacy_source": str(cfg)}, vpx_exe=exe, include_system_probes=False,
    )

    assert assessment.vpx_context.effective_config_dir == cfg
    assert assessment.state.startswith("Ready"), assessment.detail
    assert assessment.native_compatibility.cabinet_path == cfg / "Cabinet.xml"
    assert assessment.legacy_sources == ()  # already in use, so not offered for import


def test_config_folder_follows_libdof_search_order(tmp_path):
    assert dof_config.config_folder(tmp_path) == tmp_path / "directoutputconfig"
    for folder in (tmp_path, tmp_path / "Config", tmp_path / "directoutputconfig"):
        folder.mkdir(exist_ok=True)
        (folder / "GlobalConfig_B2SServer.xml").write_text("<GlobalConfig />", encoding="utf-8")
        assert dof_config.config_folder(tmp_path) == folder


def test_selected_parent_of_native_config_folder_is_still_a_source(tmp_path):
    exe = _write_fake_vpx_10_9(tmp_path / "vpx")
    cfg, _ = _write_legacy_dof(tmp_path / "DirectOutput")
    (cfg / "GlobalConfig_B2SServer.xml").unlink()  # libdof would not pick this folder up
    ini = tmp_path / "vpx" / "VPinballX.ini"
    ini.write_text(f"[Plugin.DOF]\nEnable = 1\nDOFPath = {cfg}\n", encoding="utf-8")

    assessment = dof_migration.assess_dof_setup(
        {"dof_legacy_source": str(cfg)}, vpx_exe=exe, include_system_probes=False,
    )

    assert [source.config_dir for source in assessment.legacy_sources] == [cfg]


@pytest.mark.parametrize("build", [7338, None])
def test_older_vpx_is_told_to_update_for_a_config_it_cannot_read(tmp_path, monkeypatch, build):
    _use_build(monkeypatch, build)
    exe = _write_fake_vpx_10_9(tmp_path / "vpx")
    cfg, _ = _write_legacy_dof(tmp_path / "DirectOutput")
    ini = tmp_path / "vpx" / "VPinballX.ini"
    ini.write_text(f"[Plugin.DOF]\nEnable = 1\nDOFPath = {cfg}\n", encoding="utf-8")

    assessment = dof_migration.assess_dof_setup(
        {"dof_legacy_source": str(cfg)}, vpx_exe=exe, include_system_probes=False,
    )

    assert assessment.state == "VPX update required"
    assert "7339 or later" in assessment.detail and str(cfg) in assessment.detail
    assert assessment.vpx_context.effective_config_dir == cfg / "directoutputconfig"
    assert [source.config_dir for source in assessment.legacy_sources] == [cfg]


def test_import_never_shadows_the_config_vpx_already_reads(tmp_path, monkeypatch):
    _use_build(monkeypatch, 7339)
    exe = _write_fake_vpx_10_9(tmp_path / "vpx")
    active, _ = _write_legacy_dof(tmp_path / "DirectOutput")
    other = tmp_path / "Other"
    _write_legacy_dof(other)
    ini = tmp_path / "vpx" / "VPinballX.ini"
    ini.write_text(f"[Plugin.DOF]\nEnable = 1\nDOFPath = {active}\n", encoding="utf-8")
    ctx = dof_migration.resolve_vpx_10_9_context(exe)
    source = dof_migration.inspect_legacy_source(other, "Selected folder")

    plan = dof_migration.build_migration_plan(source, ctx)

    assert not plan.can_apply
    assert any("already reads" in error for error in plan.blocking_errors)
    with pytest.raises(ValueError):
        dof_migration.execute_migration(plan)
    assert not (active / "directoutputconfig").exists()


def test_selected_vpx_exe_takes_precedence_over_other_installs(tmp_path):
    selected_dir = tmp_path / "Selected109"
    exe = _write_fake_vpx_10_9(selected_dir)
    other_dir = tmp_path / "Other109"
    _write_fake_vpx_10_9(other_dir)

    assessment = dof_migration.assess_dof_setup(
        {"vpx_exe": str(other_dir / exe.name)}, vpx_exe=exe, include_system_probes=False,
    )
    assert assessment.vpx_context.vpx_exe == exe
    assert assessment.vpx_context.libdof_dll == selected_dir / "plugins" / "dof" / "dof64.dll"


def test_only_the_bgfx_player_supplies_the_dof_plugin(tmp_path):
    folder = tmp_path / "VPX"
    exe = _write_fake_vpx_10_9(folder)
    other = folder / "VPinballX64.exe"
    other.write_bytes(exe.read_bytes())

    assessment = dof_migration.assess_dof_setup({"vpx_exe": str(other)}, include_system_probes=False)
    assert assessment.vpx_context.vpx_exe is None
    assert assessment.vpx_context.libdof_available is False
    assert assessment.state == "Not configured"


def test_relative_cli_ini_is_resolved_beside_the_player(tmp_path):
    exe = _write_fake_vpx_10_9(tmp_path / "VPX109")
    ctx = dof_migration.resolve_vpx_10_9_context(exe, vpx_arguments="-Ini Cabinet.ini")
    assert ctx.ini_source == "cli_override"
    assert ctx.ini_path == exe.parent / "Cabinet.ini"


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
    assert vpx.vpx_ini_get(("Enable", "DOFPath"), section="Plugin.DOF", path=str(ini_109)) == {
        "Enable": "1",
        "DOFPath": "",
    }
    assert vpx.vpx_ini_get(("Enable",), section="Plugin.PinMAME", path=str(ini_109)) == {"Enable": "1"}
    assert vpx.vpx_ini_get(("DOFContactors", "DOFShaker", "DOFFlippers"), section="Controller", path=str(ini_109)) == {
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


def test_migration_refresh_follows_the_source_with_a_backup_and_repair_fixes_missing(tmp_path):
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    legacy_root = tmp_path / "LegacyDOF"
    _cfg, legacy_ini_dir = _write_legacy_dof(legacy_root)

    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    source = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    dof_migration.execute_migration(dof_migration.build_migration_plan(source, ctx, mode="import"))

    dest_cfg = appdata / "VPinballX" / "10.9" / "directoutputconfig"
    migrated = (dest_cfg / "directoutputconfig30.ini").read_bytes()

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
    assert (dest_cfg / "directoutputconfig30.ini").read_bytes() == updated_legacy_ini.encode("utf-8-sig")
    assert (refresh_result.backup_dir / "directoutputconfig30.ini").read_bytes() == migrated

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

    with monkeypatch.context() as broken:
        broken.setattr(dof_migration.vpx, "vpx_ini_set", fail_ini)
        with pytest.raises(OSError, match="disk write failure"):
            dof_migration.execute_migration(plan, overwrite_custom=True)
    assert custom_cab.read_bytes() == custom_cab_bytes
    assert not (dest_cfg / "directoutputconfig30.ini").exists()
    assert ini_109.read_bytes() == ini_109_before
    assert unrelated_user_file.read_text(encoding="utf-8") == "keep me"

    # Now succeed with explicit overwrite, then explicitly roll back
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


def test_hardware_compatibility_classification_and_warning(tmp_path):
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

    # Assessment surfaces the hardware compatibility warning
    assessment = dof_migration.assess_dof_setup(
        {"vpx_exe": str(exe), "vpx_dir": str(vpx_dir)},
        vpx_exe=exe,
        appdata=appdata,
        extra_legacy_dirs=(legacy_root,),
        include_system_probes=False,
    )
    assert assessment.state == "Hardware compatibility warning"
    assert "Room Lights" in assessment.detail
    assert any("Room Lights" in warning for warning in assessment.warnings)


def test_cabinet_compatibility_exposes_detected_toys_for_preview(tmp_path):
    legacy_root = tmp_path / "LegacyCabinet"
    cfg, _ini_dir = _write_legacy_dof(legacy_root)

    compat = dof_migration.analyze_cabinet_compatibility(cfg / "Cabinet.xml")

    assert compat.parse_error == ""
    assert compat.toy_count == 3
    assert compat.cabinet_info is not None
    assert compat.cabinet_info.controllers == {"Main Pinscape", "Teensy"}
    assert [(toy.name, toy.position) for toy in compat.cabinet_info.toys] == [
        ("PF Left", "left"),
        ("PF Right", "right"),
        ("Undercab", "undercab"),
    ]


class _RecordingCanvas:
    def __init__(self):
        self.calls = []

    def delete(self, *args):
        self.calls.append(("delete", args, {}))

    def create_rectangle(self, *args, **kwargs):
        self.calls.append(("rectangle", args, kwargs))

    def create_polygon(self, *args, **kwargs):
        self.calls.append(("polygon", args, kwargs))

    def create_oval(self, *args, **kwargs):
        self.calls.append(("oval", args, kwargs))

    def create_line(self, *args, **kwargs):
        self.calls.append(("line", args, kwargs))


def test_cabinet_diagram_highlights_detected_and_selected_lighting():
    from spike2_vpx import dof

    canvas = _RecordingCanvas()
    dof.draw_cabinet_diagram(canvas, 155, 142, {"left", "speaker", "undercab"}, selected="left")

    assert canvas.calls[0] == ("delete", ("all",), {})
    ovals = [call for call in canvas.calls if call[0] == "oval"]
    lines = [call for call in canvas.calls if call[0] == "line"]
    assert len(ovals) == 20  # 9 pixels per side strip and two speaker rings
    assert ovals[0][2]["fill"] == "#79ddc5"  # selected left strip
    assert ovals[9][2]["outline"] == "#6ca6d8"  # detected speaker ring
    assert ovals[10][2]["fill"] == "#48566a"  # right strip not detected
    assert [line[2]["fill"] for line in lines] == ["#48566a", "#48566a", "#6ca6d8"]

    tiny = _RecordingCanvas()
    dof.draw_cabinet_diagram(tiny, 30, 30, {"left"})
    assert tiny.calls == [("delete", ("all",), {})]


# ----------------------------------------- Setup, Diagnostics, and Uninstall


def test_readiness_requires_the_vpx_dof_plugin_to_be_enabled(tmp_path):
    exe = _write_fake_vpx_10_9(tmp_path / "VPX109")
    appdata = tmp_path / "AppData"
    legacy_root = tmp_path / "LegacyDOF"
    _write_legacy_dof(legacy_root)
    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    source = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    dof_migration.execute_migration(dof_migration.build_migration_plan(source, ctx, mode="import"))

    def assess():
        return dof_migration.assess_dof_setup({"vpx_exe": str(exe)}, include_system_probes=False)

    assert assess().state == "Ready — native DOF"
    ini = appdata / "VPinballX" / "10.9" / "VPinballX.ini"
    vpx.vpx_ini_set({"Enable": "0"}, section="Plugin.DOF", path=str(ini))
    assert assess().state == "DOF plugin disabled"
    vpx.vpx_ini_set({"Enable": "1"}, section="Plugin.DOF", path=str(ini))
    (exe.parent / "plugins" / "dof" / "plugin-dof64.dll").unlink()
    assert assess().state == "Repair required"


def test_setup_dof_is_optional_diagnostics_redact_and_uninstall_preserves_dof(tmp_path):
    data = tmp_path / "Spike2VpxData"
    appdata = tmp_path / "AppData"
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    legacy_root = tmp_path / "LegacyDOF"
    _write_legacy_dof(legacy_root)

    app = setup_mod.Setup(data, log_to_file=False)
    app.settings["vpx_exe"] = str(exe)
    app.settings["vpx_dir"] = str(vpx_dir)
    app.save()

    assert app.check_dof().state == "Native DOF plugin detected"
    assert "dof" not in setup_mod.REQUIRED_ROWS

    # Diagnostics report distinguishes configuration readiness from runtime readiness & redacts paths
    diag = dof_migration.build_dof_diagnostics(app.dof_assessment, redact_paths=True)
    assert "Configuration readiness: Native DOF plugin detected" in diag
    assert "Static configuration checks do not verify physical" in diag
    assert str(vpx_dir) not in diag

    # Migrate DOF into APPDATA\VPinballX\10.9\directoutputconfig, then run uninstall cleanup:
    # user-owned migrated DOF config must survive uninstall completely intact!
    ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
    src = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
    res = dof_migration.execute_migration(dof_migration.build_migration_plan(src, ctx, mode="import"))
    assert res.success

    uninstall_mod.remove_player_files(data)
    assert not (data / "setup.json").exists()
    assert (appdata / "VPinballX" / "10.9" / "directoutputconfig" / "Cabinet.xml").is_file()
    assert (appdata / "VPinballX" / "10.9" / "directoutputconfig" / "directoutputconfig30.ini").is_file()
    assert (appdata / "VPinballX" / "10.9" / "VPinballX.ini").is_file()


def test_support_report_includes_redacted_dof_diagnostics(tmp_path):
    data = tmp_path / "Spike2Data"
    appdata = tmp_path / "AppData"
    app = setup_mod.Setup(data, log_to_file=False)
    checks = {
        "vpx": setup_mod.Check("Missing", "Choose VPX"),
        "dof": setup_mod.Check("Not configured", "Optional"),
    }
    report = support.report(app, checks)
    assert "== DOF Diagnostics" in report
    assert "Configuration readiness: Not configured" in report
    assert str(appdata) not in report


def test_dof_page_optional_setup_readiness_and_browsed_source(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from spike2_vpx import dof

    data = tmp_path / "Spike2Data"
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    legacy_root = tmp_path / "Legacy108"
    _write_legacy_dof(legacy_root)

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
        changed = []
        page = dof.DofPage(root, ttk.Frame(root), setup=app, on_changed=lambda: changed.append(True))
        page.refresh()
        assert page.assessment.state == "Native DOF plugin detected"
        assert app.dof_assessment is page.assessment
        assert page.import_button.instate(["disabled"])
        monkeypatch.setattr(dof.filedialog, "askdirectory", lambda **_kwargs: str(legacy_root))
        monkeypatch.setattr(page, "refresh_async", lambda: page.refresh())
        page.browse_legacy_source()
        assert app.settings["dof_legacy_source"] == str(legacy_root)
        assert changed == [True]
        assert page.assessment.state == "Legacy DOF detected"
        assert page.import_button.instate(["!disabled"])
    finally:
        root.destroy()


def test_review_regressions_xml_encodings_repair_rollback_and_deps(tmp_path):
    vpx_dir = tmp_path / "VPX109Portable"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"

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

    # 2. _inspect_native_config_dir expands {GlobalConfigDir} in IniFilesPath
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

    # 3. Repair mode repairs GlobalConfig pointing to a missing cabinet file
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

    # 4. Missing libdof dependency reports Repair required, not Native configuration missing
    (vpx_dir / "plugins" / "dof" / "hidapi64.dll").unlink()
    assessment = dof_migration.assess_dof_setup(
        {"vpx_exe": str(exe), "vpx_dir": str(vpx_dir)},
        vpx_exe=exe,
        appdata=appdata,
        include_system_probes=False,
    )
    assert assessment.state == "Repair required"
    assert "hidapi64.dll" in assessment.detail


def test_rollback_removes_created_vpx_ini_after_refresh(tmp_path):
    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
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


def test_dof_page_controls_follow_import_and_rollback_state(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from spike2_vpx import dof

    vpx_dir = tmp_path / "VPX109"
    exe = _write_fake_vpx_10_9(vpx_dir)
    appdata = tmp_path / "AppData"
    legacy_root = tmp_path / "Legacy108"
    _write_legacy_dof(legacy_root)
    opened_folders = []
    monkeypatch.setattr(dof.os, "startfile", opened_folders.append, raising=False)

    app = setup_mod.Setup(tmp_path / "Spike2Data", log_to_file=False)
    app.settings["vpx_exe"] = str(exe)
    app.settings["vpx_dir"] = str(vpx_dir)
    app.settings["dof_legacy_source"] = str(legacy_root)

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tcl/Tk unavailable")
    try:
        root.withdraw()
        page = dof.DofPage(root, ttk.Frame(root), setup=app)
        page.refresh()
        assert page.import_button.instate(["!disabled"])
        assert page.repair_button.instate(["disabled"])
        assert page.rollback_button.instate(["disabled"])
        assert page.runtime_summary.get()
        assert page.diagnostics_button.instate(["!disabled"])
        assert page.open_folder_button.instate(["disabled"])
        legacy_cab = page.assessment.legacy_sources[0].cabinet_path
        assert page.cabinet_path.get() == str(legacy_cab)
        assert [(toy.name, toy.position) for toy in page.toys] == [
            ("PF Left", "left"),
            ("PF Right", "right"),
            ("Undercab", "undercab"),
        ]
        assert len(page.inventory.get_children()) == 3
        assert "2 configured controller(s) · 3 configured toy(s)." in page.cabinet_status.get()
        page.open_folder_button.invoke()
        assert opened_folders == []
        assert page.open_legacy_folder_button.instate(["!disabled"])
        page.open_legacy_folder_button.invoke()
        assert opened_folders == [page.assessment.legacy_sources[0].config_dir]

        ctx = dof_migration.resolve_vpx_10_9_context(exe, appdata=appdata)
        src = dof_migration.discover_legacy_dof(extra_dirs=(legacy_root,), include_system_probes=False)[0]
        assert dof_migration.execute_migration(dof_migration.build_migration_plan(src, ctx, mode="import")).success
        page.refresh()
        assert page.assessment.state == "Ready — native DOF"
        assert page.repair_button.instate(["!disabled"])
        assert page.rollback_button.instate(["!disabled"])
        assert page.cabinet_path.get() == str(ctx.effective_config_dir / "Cabinet.xml")
        assert len(page.toys) == 3
        page.open_folder_button.invoke()
        assert opened_folders[-1] == ctx.effective_config_dir
    finally:
        root.destroy()
