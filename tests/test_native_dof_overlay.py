from pathlib import Path
import re
from xml.etree import ElementTree

import pytest

from spike2_vpx import native_dof_overlay as overlay


def config(path, text):
    path.write_bytes(text.replace("\n", "\r\n").encode())
    return path


def cabinet(base, number, width):
    return config(base / "Cabinet.xml", f"""<Cabinet><Toys>
        <LedStrip><Name>Matrix</Name><Width>{width}</Width><Height>8</Height></LedStrip>
        <LedWizEquivalent><LedWizNumber>{number}</LedWizNumber><Outputs>
            <LedWizEquivalentOutput><OutputName>Matrix</OutputName>
                <LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>
        </Outputs></LedWizEquivalent>
    </Toys></Cabinet>""")


def global_config(folder, rules):
    return config(folder / "GlobalConfig_B2SServer.xml", f"""<GlobalConfig>
        <CabinetConfigFilePattern>{{GlobalConfigDir}}/Cabinet.xml</CabinetConfigFilePattern>
        <IniFilesPath>{rules}</IniFilesPath>
        <TableConfigFilePatterns><FilePattern>{{GlobalConfigDir}}/UserTable.xml</FilePattern></TableConfigFilePatterns>
    </GlobalConfig>""")


@pytest.mark.parametrize(("rgb_board", "toy_board", "width", "labels", "cells"), [
    (37, 51, 56, '"Shaker","Gear","Beacon"', "0,0,E34"),
    (30, 8, 128, '"Beacon","Gear","Shaker Motor"', "E34,0,0"),
])
def test_overlay_adapts_to_cabinet_without_touching_source(tmp_path, rgb_board, toy_board, width, labels, cells):
    base = tmp_path / "vpx"
    cfg = base / "directoutputconfig"
    cfg.mkdir(parents=True)
    external = tmp_path / "exported configs"
    external.mkdir()
    table = tmp_path / "Table.vpx"
    original_files = [
        cabinet(cfg, rgb_board, width),
        global_config(cfg, external),
        config(external / f"directoutputconfig{toy_board}.ini",
               f'[Config DOF]\n# "Rom",{labels}\nmtl_180h,{cells}\nuser,1,2,3\n'),
        config(external / f"directoutputconfig{rgb_board}.ini",
               '[Config DOF]\n# "Rom","Matrix"\nmtl_180h,W7 Red AL0 AW100 L40\n'),
        config(external / "DirectOutputShapes.xml", "<ShapeDefinitions><BitmapFilePattern>"
               "{DllDir}/DirectOutputShapes.png</BitmapFilePattern>" +
               "".join(f"<Shape><Name>Letter{letter}</Name></Shape>" for letter in sorted(set("METALLICA"))) +
               "</ShapeDefinitions>"),
        config(external / "DirectOutputShapes.png", "fixture: bitmap loaded by libdof, not Python"),
        config(external / "tablemappings.xml", "<Mappings/>"),
    ]
    originals = {path:path.read_bytes() for path in original_files}
    out = tmp_path / "one-session"
    out.mkdir()
    product = overlay.build(out, base, base, table, "mtl_180h", "metallica_spike", {})
    assert product.events == frozenset(f"L{i}" for i in range(901,910))
    actual = out / "directoutputconfig"
    merged = (actual / original_files[2].name).read_text()
    assert "S8 M70 MAX600 I16" in merged
    assert ("mtl_180h,S8" in merged) == (cells[0] == "0")
    assert "user,1,2,3" in merged
    row = (actual / original_files[3].name).read_text()
    assert "W7 Red AL0 AW100 L40" in row
    areas = [(width * int(left) // 100, width * (int(left)+int(size)) // 100)
             for left, size in re.findall(r"L9\d+ #FFBF00 M1 AT0 AH100 AL(\d+) AW(\d+)", row)]
    assert len(areas) == 9 and all(a[1] < b[0] for a, b in zip(areas, areas[1:]))
    assert (actual / "tablemappings.xml").read_bytes() == originals[original_files[-1]]
    global_root = ElementTree.parse(actual / "GlobalConfig_B2SServer.xml").getroot()
    assert Path(global_root.findtext("CabinetConfigFilePattern")) == cfg / "Cabinet.xml"
    assert Path(global_root.findtext("IniFilesPath")) == actual
    assert (actual / "DirectOutputShapes.xml").is_file()
    assert {path:path.read_bytes() for path in original_files} == originals


def test_overlay_ignores_ambiguous_shaker_and_foreign_event(tmp_path):
    base = tmp_path / "base"
    cfg = base / "directoutputconfig"
    cfg.mkdir(parents=True)
    one = config(cfg / "directoutputconfig8.ini",
                 '[Config DOF]\n# "Rom","Gear","Shaker"\njohnwick,0,0\n')
    two = config(cfg / "directoutputconfig13.ini",
                 '[Config DOF]\n# "Rom","Beacon","Shaker"\njohnwick,E905,0\n')
    out = tmp_path / "session"
    out.mkdir()
    product = overlay.build(out, base, cfg, tmp_path / "T.vpx", "johnwick", "john_wick_le", {})
    assert not product.events
    for source in (one, two):
        assert (out / "directoutputconfig" / source.name).read_bytes() == source.read_bytes()


def test_exact_profile_tier_wins_across_controllers(tmp_path):
    docs = {}
    for n, name in enumerate(("mtl", "mtl_180h", "mtl_180")):
        path = config(tmp_path / f"directoutputconfig{n}.ini", f"[Config DOF]\n{name},0\n")
        docs[path] = overlay.dof_config.parse_ini(path)
    selected = list(overlay._active_rows(docs, "mtl_180h").values())
    assert [row[1] for row in selected] == ["mtl_180h"]


def test_prior_matrix_layout_is_refreshed_as_one_word(tmp_path):
    base = tmp_path / "base"
    cfg = base / "directoutputconfig"
    cfg.mkdir(parents=True)
    cabinet(cfg, 37, 56)
    global_config(cfg, cfg)
    config(cfg / "DirectOutputShapes.xml", "<ShapeDefinitions>" +
           "".join(f"<Shape><Name>Letter{letter}</Name></Shape>" for letter in sorted(set("METALLICA"))) +
           "</ShapeDefinitions>")
    rules = "/".join(f"L{901+i} Amber AT0 AH100 AL{1+11*i} AW10 SHPLetter{letter} L1"
                     for i, letter in enumerate("METALLICA"))
    src = config(cfg / "directoutputconfig37.ini", '[Config DOF]\n# "Rom","Matrix"\nmtl_180h,'+rules+'\n')
    original = src.read_bytes()
    out = tmp_path / "session"
    out.mkdir()
    product = overlay.build(out, base, base, tmp_path / "T.vpx", "mtl_180h", "metallica_spike", {})
    assert len(product.events) == 9
    merged = (out / "directoutputconfig" / src.name).read_text()
    assert merged.count("SHPLetter") == 9 and " AW10 " not in merged and src.read_bytes() == original


def test_native_host_keeps_the_overlay_until_the_helper_finishes(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from test_native_dof_hotfix import pc

    staged = []
    finished = []
    observed = []

    def build(folder, *args, **kwargs):
        staged.append(Path(folder))
        return overlay.Overlay((1310, 1), frozenset({"S900"}))

    class Process:
        def __init__(self, dll, base, **kwargs):
            self.base = Path(base)

        def Init(self, host, table, rom):
            assert self.base.is_dir()

        def UpdateTableElement(self, *event):
            observed.append(event)

        def Finish(self):
            assert self.base.is_dir()
            finished.append(True)

    monkeypatch.setattr(pc, "libdof_base_dir", lambda: str(tmp_path))
    monkeypatch.setattr(pc, "native_dof_overlay", SimpleNamespace(build=build))
    monkeypatch.setattr(pc, "_LibDofProcess", Process)
    host = pc.DofHost("aerosmith", "T.vpx", libdof_dlls=["dof64.dll"], backend="native",
                      native_cabinet=("aerosmith", {}, False, str(tmp_path)))
    assert host.up and host.expression_plan == (1310, 1)
    host.send_state("S", 900, 1)
    host.send_state("S", 901, 1)
    host.finish()
    assert finished and observed == [("S", 900, 1)]
    assert staged and not staged[0].exists()


def test_mechanism_events_require_the_cabinet_binding():
    from types import SimpleNamespace
    from test_native_dof_hotfix import pc

    sent = []
    host = SimpleNamespace(up=True, _backend="native", rom="johnwick",
                           send_state=lambda *args: sent.append(args), spike2_events=frozenset({"E905"}))
    bridge = SimpleNamespace(dof=host, b2s=None, native_title="john_wick_le", _outputs_cleared=False,
                             sw_ids={(9, 3): 12, (9, 4): 13}, mrg=bytearray(20))
    def poll(a, b):
        bridge.mrg[12:14] = bytes((a, b))
        pc.native_dof_extra_toys.poll(bridge, None, None)
    poll(0, 0)
    poll(1, 0)
    poll(0, 0)
    poll(0, 0)
    poll(0, 1)
    assert sent == [("E", 905, 1), ("E", 905, 0)]
    host.spike2_events = frozenset()
    poll(0, 0)
    assert len(sent) == 2


def test_all_bundled_card_maps_publish_a_stern_shaker_event():
    from test_native_dof_hotfix import pc

    maps = sorted(path for path in Path(pc.HERE).glob("*.json")
                  if path.name.endswith((".vpxmap.json", ".shadow.json")))
    assert len(maps) == 34
    for path in maps:
        mapping = pc.VpxMap()
        mapping.load(path)
        expected = 35 if path.name.startswith("foo_fighters_") else 8 if path.name.startswith("metallica_") else 900
        assert expected in mapping.dof_coils[(1, 0)], path.name
        if expected == 900:
            assert 900 not in mapping.solenoids
    for variant in ("jurassic_park_le", "jurassic_park_30th_le"):
        mapping = pc.VpxMap(variant)
        assert 901 in mapping.dof_coils[(9, 1)]
        assert 901 not in mapping.solenoids


@pytest.mark.parametrize(("rom", "title", "exported_rom"), [
    ("jaws", "jaws_le", "jaws"),
    ("JPsfoofighters", "foo_fighters_le", "jaws"),
    ("JPsfoofighters", "foo_fighters_le", None),
])
def test_expression_lighting_uses_cabinet_outputs_in_the_private_copy(tmp_path, rom, title, exported_rom):
    base = tmp_path / "base"
    cfg = base / "directoutputconfig"
    cfg.mkdir(parents=True)
    config(cfg / "Cabinet.xml", """<Cabinet><Toys>
        <LedStrip><Name>PF Right</Name><Width>1</Width><Height>99</Height></LedStrip>
        <LedStrip><Name>PF Left</Name><Width>1</Width><Height>99</Height></LedStrip>
        <LedWizEquivalent><LedWizNumber>30</LedWizNumber><Outputs>
            <LedWizEquivalentOutput><OutputName>PF Right</OutputName>
                <LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>
            <LedWizEquivalentOutput><OutputName>PF Left</OutputName>
                <LedWizEquivalentOutputNumber>4</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>
        </Outputs></LedWizEquivalent>
    </Toys></Cabinet>""")
    effects = ["E200 Blue AL0 AW100"] * 2
    ini = '[Config DOF]\n# "Rom","PF Right","PF Left"\n'
    if exported_rom:
        ini += ",".join((exported_rom, *effects)) + "\n"
    source = config(cfg / "directoutputconfig30.ini", ini)
    original = source.read_bytes()
    out = tmp_path / "session"
    out.mkdir()
    product = overlay.build(out, base, cfg, tmp_path / "T.vpx", rom, title, {})
    assert product.expression is not None and product.expression[0]
    merged = overlay.dof_config.parse_ini(out / "directoutputconfig" / source.name)
    rows = {profile: cells for _, profile, cells in merged.rows}
    rules = overlay.dof_config.padcabinet.strip_dof_lines(*product.expression)
    assert rows[rom] == [rules["right"], rules["left"]]
    if exported_rom and exported_rom != rom:
        assert rows[exported_rom] == effects
    if exported_rom != rom:
        assert not product.events
    assert source.read_bytes() == original

    fallback = tmp_path / "session-no-rgb"
    fallback.mkdir()
    product = overlay.build(fallback, base, cfg, tmp_path / "T.vpx", rom, title, {},
                            expression_source=False)
    assert product.expression is None
    assert (fallback / "directoutputconfig" / source.name).read_bytes() == original


def test_variant_titles_keep_shaker_gear_alias_and_captions(tmp_path):
    base = tmp_path / "base"
    cfg = base / "directoutputconfig"
    cfg.mkdir(parents=True)
    cabinet(cfg, 37, 56)
    global_config(cfg, cfg)
    config(cfg / "directoutputconfig8.ini", '[Config DOF]\n# "Rom","Gear","Shaker"\ngodzilla,0,0\n')
    config(cfg / "directoutputconfig37.ini", '[Config DOF]\n# "Rom","Matrix"\ngodzilla,0\n')
    config(cfg / "DirectOutputShapes.xml", "<ShapeDefinitions>" +
           "".join(f"<Shape><Name>Letter{c}</Name></Shape>" for c in sorted(set("EXTRABALLSHOOTAGAIN"))) +
           "</ShapeDefinitions>")

    assert overlay.resolve_rom(base, tmp_path / "T.vpx", "gz_70th", "godzilla_le_70th") == "godzilla"

    out_off = tmp_path / "session-off"
    out_off.mkdir()
    product_off = overlay.build(out_off, base, cfg, tmp_path / "T.vpx", "godzilla", "godzilla_le_70th", {})
    assert "S900" in product_off.events
    assert "E906" in product_off.events
    assert product_off.captions == {}

    out_on = tmp_path / "session-on"
    out_on.mkdir()
    product_on = overlay.build(
        out_on, base, cfg, tmp_path / "T.vpx", "godzilla", "godzilla_le_70th",
        {overlay.CAPTIONS_SETTING: True},
    )
    assert 8901 in product_on.captions and 8902 in product_on.captions


def test_vpx_map_extends_stern_dof_only_for_native_sessions(tmp_path, monkeypatch):
    import json
    from test_native_dof_hotfix import pc

    session = tmp_path / "session"
    session.mkdir()
    settings = {}
    monkeypatch.setenv("PAD_NATIVE_SESSION", str(session))
    monkeypatch.setattr(pc.padlaunch, "kit_load", lambda: settings)

    # Legacy session must NOT load stern_dof_maps.json extensions (e.g. Deadpool S891..S895).
    (session / "session.json").write_text(
        json.dumps({"session": str(session), "dof_backend": "legacy"}),
        encoding="utf-8",
    )
    legacy_map = pc.VpxMap("deadpool_pro_v7")
    assert 891 not in legacy_map.dof_sols

    # Native sessions load stern_dof_maps.json extensions by default.
    (session / "session.json").write_text(
        json.dumps({"session": str(session), "dof_backend": "native"}),
        encoding="utf-8",
    )
    native_map = pc.VpxMap("deadpool_pro_v7")
    assert native_map.dof_sols[891] == (8, 2)
    settings["native_stern_dof"] = False
    assert 891 not in pc.VpxMap("deadpool_pro_v7").dof_sols


def test_dof_install_apply_is_idempotent_and_creates_backup(tmp_path):
    from spike2_vpx import dof_install

    base = tmp_path / "base"
    cfg = base / "directoutputconfig"
    cfg.mkdir(parents=True)
    cabinet(cfg, 37, 56)
    global_config(cfg, cfg)
    ini = config(cfg / "directoutputconfig37.ini", '[Config DOF]\n# "Rom","Matrix"\nmtl_180h,0\n')
    config(cfg / "DirectOutputShapes.xml", "<ShapeDefinitions>" +
           "".join(f"<Shape><Name>Letter{c}</Name></Shape>" for c in sorted(set("METALICXRBSOHGN"))) +
           "</ShapeDefinitions>")

    kit = {overlay.PORTABLE_SETTING: True, overlay.CAPTIONS_SETTING: True}
    first = dof_install.apply(base, kit, roms=["mtl_180h"])
    assert first.files == (ini.name,)
    assert first.profiles == 1
    assert first.backup is not None and (first.backup / ini.name).is_file()

    second = dof_install.apply(base, kit, roms=["mtl_180h"])
    assert second.files == ()
    assert second.backup is None


def test_attach_marks_host_when_captions_empty():
    from types import SimpleNamespace
    import spike2_metallica_awards as awards

    host = SimpleNamespace(how="VPX 10.9 libdof", up=True, caption_events={})
    bridge = SimpleNamespace(dof=host, rig=SimpleNamespace(label="native engine"))
    awards.attach(bridge, host, lambda _msg: None)
    assert bridge._stern_award_host is host


@pytest.mark.parametrize(("kit", "expected_disable_b2s"), [
    ({"native_stern_dof": True}, False),
    ({"native_dof_disable_b2s": True}, True),
])
def test_play_native_respects_native_dof_disable_b2s(tmp_path, monkeypatch, kit, expected_disable_b2s):
    import contextlib
    import sys
    from types import SimpleNamespace
    import play_spike2

    class _Abort(RuntimeError):
        pass

    seen = []
    monkeypatch.setitem(sys.modules, "win32event", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace())
    monkeypatch.setattr(play_spike2, "native_lcd_for_player", lambda *_args: True)
    monkeypatch.setattr(play_spike2, "require_native_lcd", lambda *_args: None)
    monkeypatch.setattr(play_spike2.vpx_lcd, "placement_target", lambda *_args: (0, 0, 100, 100))
    monkeypatch.setattr(play_spike2, "check_controller", lambda: False)
    monkeypatch.setattr(play_spike2.padcontroller, "_dof_backend_preference", lambda: "native")
    monkeypatch.setattr(play_spike2, "_launch_dof_base", lambda *_args: str(tmp_path))
    monkeypatch.setattr(play_spike2.padcontroller, "_native_dof_eligible", lambda *_args, **_kw: (True, str(tmp_path)))
    monkeypatch.setattr(play_spike2.padlaunch, "kit_load", lambda: dict(kit))
    monkeypatch.setattr(play_spike2, "_stage_native_dof_scripts", lambda *_args, **_kwargs: None)

    def fake_bgfx_ini(exe, cleanup, disable_b2s, **_kwargs):
        seen.append(disable_b2s)
        if not disable_b2s:
            settings = table.parent / "B2STableSettings.xml"
            assert b"<ArePluginsOn>0</ArePluginsOn>" in settings.read_bytes()
        raise _Abort("stop after checking disable_b2s")

    monkeypatch.setattr(play_spike2, "bgfx_launch_ini", fake_bgfx_ini)
    launch = SimpleNamespace(data=tmp_path, original_table="", dof_base="", dof_player_dir="",
                             dof_backend="", display_rect=None)
    table = tmp_path / "stage" / "T.vpx"
    table.parent.mkdir()
    table.write_bytes(b"")
    original = tmp_path / "Original.vpx"
    original.write_bytes(b"")
    exe = tmp_path / "VPinballX_BGFX64.exe"
    exe.write_bytes(b"")

    with pytest.raises(_Abort):
        play_spike2.play_native(launch, exe, table, 5, original_table=original)
    assert seen == [expected_disable_b2s]
