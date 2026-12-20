"""PAD-1304: a three-screen cabinet under Visual Pinball - the backglass on a
screen of its own (<table>.res), B2S's DMD hidden, the START and LOCKDOWN
button lights to DOF as E events, BACKBOX GI to the backglass bulbs picked."""
import json
import os
import shutil
import struct
import sys
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
import xml.etree.ElementTree as ET

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
VPX = os.path.join(os.path.dirname(HERE), "tools", "spike2_emu", "vpx")
for p in (VPX, os.path.dirname(VPX)):
    if p not in sys.path:
        sys.path.insert(0, p)

import padcabinet  # noqa: E402

MONS = [{"n": 1, "x": 0, "y": 0, "w": 2560, "h": 1440, "primary": True},
        {"n": 2, "x": 2560, "y": 0, "w": 1920, "h": 1080, "primary": False},
        {"n": 3, "x": -1280, "y": 0, "w": 1280, "h": 1024, "primary": False}]

#: device_xy.txt rows as the rig writes them (class name x y w h grp index conn image),
#: John Wick LE's cabinet board rows among them
DEVICE_XY = """# john_wick_le device positions, from the game binary.
# class   name                                   x     y    w    h  grp index  conn   image
led       BACKBOX GI                             0     0   30   30    4     0  -      System/TestMode/backbox
led       START BUTTON                         102   228   30   30    5     2  -      System/TestMode/spike_2_cabinet_front_cropped
led       TOURNAMENT START                     102   277   30   30    5     3  -      System/TestMode/spike_2_cabinet_front_cropped
led       LOCKDOWN BUTTON-G                    250   169   30   30    5     4  -      System/TestMode/spike_2_cabinet_front_cropped
led       LOCKDOWN BUTTON-R                    250   169   30   30    5     5  -      System/TestMode/spike_2_cabinet_front_cropped
led       LOCKDOWN BUTTON-B                    250   169   30   30    5     7  2a     System/TestMode/spike_2_cabinet_front_cropped
led       JOB START FLASH                      259   349   20   20    7    51  8c     playfield
"""


def _tables(tmp_path, device=DEVICE_XY, exact="4 0\n5 1\n7 8\n", led_io=None):
    d = tmp_path / "tables" / "john_wick_le"
    d.mkdir(parents=True)
    if device is not None:
        (d / "device_xy.txt").write_text(device, encoding="utf-8")
    if exact:
        (d / "group_node_exact.txt").write_text(exact, encoding="utf-8")
    if led_io is not None:
        (d / "led_io.txt").write_text(led_io, encoding="utf-8")
    return str(d)


def test_cabinet_lights_by_name_from_the_device_table(tmp_path):
    got = padcabinet.cabinet_leds(_tables(tmp_path))
    # TOURNAMENT START is distinct from START BUTTON; JOB START FLASH is ignored
    assert got == {
        "backbox_gi": [(0, 0)],
        "start": [(1, 2)],
        "tournament_start": [(1, 3)],
        "lockdown": [(1, 4), (1, 5), (1, 7)],
    }


def test_cabinet_lights_from_led_io_and_the_platform_places(tmp_path):
    # a device table without the cabinet rows: led_io.txt's names
    led_io = ("# node idx name x y\n"
              "  0    0  BACKBOX GI                 10   20  backbox\n"
              "  1    2  START BUTTON               10   20  cabinet\n")
    d = _tables(tmp_path, device=DEVICE_XY.splitlines()[0] + "\n", led_io=led_io)
    assert padcabinet.cabinet_leds(d) == {"backbox_gi": [(0, 0)], "start": [(1, 2)]}
    # a device table the rig could not read (no rows): every Spike 2 title's places
    d2 = str(tmp_path / "blank")
    os.makedirs(d2)
    assert padcabinet.cabinet_leds(d2) == padcabinet.SPIKE2_PLACES
    # one that reads but names none of them (Elvira 3): none, not a guess
    d3 = tmp_path / "elvira3"
    d3.mkdir()
    (d3 / "device_xy.txt").write_text(DEVICE_XY.splitlines()[-1] + "\n", encoding="utf-8")
    (d3 / "group_node_exact.txt").write_text("7 8\n", encoding="utf-8")
    assert padcabinet.cabinet_leds(str(d3)) == {}


def test_settings_defaults_and_updates():
    c = padcabinet.settings({})
    assert c == {"backglass": 0, "hide_dmd": False, "dof_start": 0, "dof_lockdown": 0, "dof_shaker": 0,
                 "dof_strips": 0, "strip_parts": 1,
                 "gi_bulbs": {}}
    kit = padcabinet.update({"library": "x"}, backglass=2, hide_dmd=True, dof_start=190)
    assert kit["library"] == "x"
    kit = padcabinet.set_bulbs(kit, "jaws_le", ["g1", "g2", ""])
    c = padcabinet.settings(json.loads(json.dumps(kit)))
    assert (c["backglass"], c["hide_dmd"], c["dof_start"], c["dof_lockdown"]) == (2, True, 190, 0)
    assert c["gi_bulbs"] == {"jaws_le": ["g1", "g2"]}
    assert padcabinet.settings(padcabinet.set_bulbs(kit, "jaws_le", []))["gi_bulbs"] == {}
    assert padcabinet.settings({"cabinet": {"dof_start": -5, "backglass": "x"}})["dof_start"] == 0
    with pytest.raises(KeyError):
        padcabinet.update({}, nonsense=1)
    assert padcabinet.expression_brightness({}) == (100, 25)
    bright_kit = padcabinet.set_expression_brightness(kit, strip=50, speaker=10)
    assert padcabinet.expression_brightness(bright_kit) == (50, 10)
    assert padcabinet.expression_brightness(padcabinet.set_strip_mode(bright_kit, "auto")) == (50, 10)
    assert padcabinet.expression_brightness(padcabinet.set_expression_brightness({}, strip=0, speaker=200)) == (1, 100)


SCREENRES = """1920
1080
1280
1024
2
0
0
800
200
100
800
0
"""


def test_res_puts_the_backglass_on_the_screen_picked(tmp_path):
    out = tmp_path / "Jaws (PAD).vpx"
    out.write_bytes(b"")
    (tmp_path / "ScreenRes.txt").write_text(SCREENRES, encoding="utf-8")
    kit = padcabinet.update({}, backglass=3)
    said = padcabinet.write_res(str(out), kit, MONS, b2s_dirs=[])
    res = tmp_path / "Jaws (PAD).res"
    lines = res.read_text(encoding="utf-8").splitlines()
    assert lines[0] == padcabinet.RES_MARK
    # playfield and DMD as the ScreenRes.txt has them; the backglass fills screen 3,
    # named by its left edge
    assert lines[1:] == ["1920", "1080", "1280", "1024", "@-1280", "0", "0", "800", "200", "100", "800", "0"]
    assert padcabinet.parse_screenres(res.read_text(encoding="utf-8"))[4] == "@-1280"
    assert b"\r\n" in res.read_bytes()
    assert "screen 3 (1280x1024)" in said[0]
    # a "# V2" ScreenRes (a background picture) stays a V2 file
    (tmp_path / "ScreenRes.txt").write_text("# V2\n" + SCREENRES + "0\n0\n10\n10\nC:\\bg.png\n",
                                            encoding="utf-8")
    padcabinet.write_res(str(out), kit, MONS, b2s_dirs=[])
    v2 = res.read_text(encoding="utf-8").splitlines()
    assert v2[1] == "# V2" and v2[-1] == "C:\\bg.png" and v2[6] == "@-1280"
    # no ScreenRes.txt anywhere: the main screen is the playfield, no DMD
    (tmp_path / "ScreenRes.txt").unlink()
    padcabinet.write_res(str(out), padcabinet.update({}, backglass=2), MONS, b2s_dirs=[])
    assert res.read_text(encoding="utf-8").splitlines()[1:8] == ["2560", "1440", "1920", "1080", "@2560", "0", "0"]
    # back to where B2S puts it: the .res goes
    said = padcabinet.write_res(str(out), {}, MONS, b2s_dirs=[])
    assert not res.exists() and "removed" in said[0]
    # a .res the person wrote is never touched
    res.write_text("1\n2\n", encoding="utf-8")
    said = padcabinet.write_res(str(out), padcabinet.update({}, backglass=2), MONS, b2s_dirs=[])
    assert res.read_text(encoding="utf-8") == "1\n2\n" and "your own" in said[0]
    padcabinet.write_res(str(out), {}, MONS, b2s_dirs=[])
    assert res.exists()


def test_hide_b2s_dmd_keeps_the_rest_of_the_settings(tmp_path):
    xml = tmp_path / "B2STableSettings.xml"
    # showing it when there is no file: no file made
    assert not padcabinet.set_hide_b2s_dmd(str(tmp_path), "mtl_180h", False) and not xml.exists()
    assert padcabinet.set_hide_b2s_dmd(str(tmp_path), "mtl_180h", True)
    root = ET.parse(xml).getroot()
    assert root.tag == "B2STableSettings" and root.find("mtl_180h/HideB2SDMD").text == "1"
    # B2S's own file: other tables and keys kept
    xml.write_text("<?xml version=\"1.0\"?><B2STableSettings><ArePluginsOn>1</ArePluginsOn>"
                   "<jaws><HideGrill>1</HideGrill></jaws><mtl_180h><HideDMD>2</HideDMD>"
                   "<HideB2SDMD>0</HideB2SDMD></mtl_180h></B2STableSettings>", encoding="utf-8")
    assert padcabinet.set_hide_b2s_dmd(str(tmp_path), "mtl_180h", True)
    assert not padcabinet.set_hide_b2s_dmd(str(tmp_path), "mtl_180h", True)      # already
    root = ET.parse(xml).getroot()
    assert root.find("ArePluginsOn").text == "1" and root.find("jaws/HideGrill").text == "1"
    assert root.find("mtl_180h/HideDMD").text == "2" and root.find("mtl_180h/HideB2SDMD").text == "1"
    assert padcabinet.set_hide_b2s_dmd(str(tmp_path), "mtl_180h", False)
    assert ET.parse(xml).getroot().find("mtl_180h/HideB2SDMD").text == "0"
    # a file that does not parse is the person's: left alone
    xml.write_text("<B2STableSettings><broken>", encoding="utf-8")
    assert not padcabinet.set_hide_b2s_dmd(str(tmp_path), "mtl_180h", True)
    assert xml.read_text(encoding="utf-8") == "<B2STableSettings><broken>"
    # a name that is no XML tag is never written
    assert not padcabinet.set_hide_b2s_dmd(str(tmp_path), "../x y", True)


def test_b2s_plugins_are_session_switchable_without_losing_table_settings(tmp_path):
    xml = tmp_path / "B2STableSettings.xml"
    xml.write_text("<?xml version=\"1.0\"?><B2STableSettings><ArePluginsOn>1</ArePluginsOn>"
                   "<jaws><HideGrill>1</HideGrill></jaws></B2STableSettings>", encoding="utf-8")

    assert padcabinet.set_b2s_plugins(tmp_path, False)
    root = ET.parse(xml).getroot()
    assert root.find("ArePluginsOn").text == "0"
    assert root.find("jaws/HideGrill").text == "1"
    assert not padcabinet.set_b2s_plugins(tmp_path, False)

    xml.write_text("<B2STableSettings><broken>", encoding="utf-8")
    assert not padcabinet.set_b2s_plugins(tmp_path, True)
    assert xml.read_text(encoding="utf-8") == "<B2STableSettings><broken>"


def test_bulb_names_of_a_backglass(tmp_path):
    b2s = tmp_path / "t.directb2s"
    b2s.write_text('<?xml version="1.0"?><DirectB2SData><Name Value="t"/><Illumination>'
                   '<Bulb ID="1" Name="g1" Image="AAAA"/><Bulb ID="2" Name="" Image="AAAA"/>'
                   '<Bulb ID="3" Name="e1"/><Bulb ID="4" Name="g1"/></Illumination></DirectB2SData>',
                   encoding="utf-8")
    assert padcabinet.bulb_names(str(b2s)) == ["g1", "e1"]
    assert padcabinet.bulb_names(str(tmp_path / "none.directb2s")) == []


REAL_B2S = r"C:\tmp\vpx_new\JAWS_50Th_Anniversary.3.2\JAWS_50Th_Anniversary.directb2S"


@pytest.mark.skipif(not os.path.exists(REAL_B2S), reason="a real backglass on this PC")
def test_bulb_names_of_a_real_backglass():
    assert padcabinet.bulb_names(REAL_B2S) == ["1", "e1", "e2", "g1", "g2", "2", "g4", "g3", "11"]


class FakeDOF:
    def __init__(self):
        self.got = []

    def Init(self, host, table, rom):
        pass

    def UpdateTableElement(self, kind, n, v):
        self.got.append((kind, n, v))

    def Finish(self):
        pass


def test_dof_host_releases_devices_if_init_succeeds_after_the_timeout(monkeypatch):
    pc = pytest.importorskip("padcontroller")
    resume_init, finished = Event(), Event()

    class SlowDOF(FakeDOF):
        def Init(self, host, table, rom):
            assert resume_init.wait(5)

        def Finish(self):
            finished.set()

    monkeypatch.setattr(pc.DofHost, "INIT_WAIT_S", 0)
    device = SlowDOF()
    host = pc.DofHost("test_rom", "x.vpx", factory=lambda: device)
    try:
        assert not host.up
        assert "did not finish starting" in host.why
        resume_init.set()
        assert finished.wait(2)
        host._thread.join(2)
        assert not host._thread.is_alive()
        assert not host.up
        assert not device.got
    finally:
        resume_init.set()
        host.finish()


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_dof_init_falls_back_only_after_releasing_the_failed_com_object(monkeypatch, cleanup_fails):
    pc = pytest.importorskip("padcontroller")
    attempts = []

    class BrokenDOF(FakeDOF):
        def Init(self, host, table, rom):
            attempts.append("Init")
            raise OSError("registered DOF failed to initialize")

        def Finish(self):
            attempts.append("Finish")
            if cleanup_fails:
                raise OSError("could not release devices")

    def dispatch(name):
        attempts.append(name)
        if name == pc.DofHost.PROGID:
            return BrokenDOF()
        raise OSError("no class registration")

    client = SimpleNamespace(Dispatch=dispatch)
    monkeypatch.setitem(sys.modules, "win32com", SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    fallback = FakeDOF()
    helper = Mock(return_value=fallback)
    monkeypatch.setattr(pc, "_DofProcess", helper)
    host = pc.DofHost("test_rom", "x.vpx", dlls=[("dof.dll", ["powershell"])])
    try:
        assert attempts[:3] == [pc.DofHost.PROGID, "Init", "Finish"]
        if cleanup_fails:
            assert not host.up
            assert "Init through" in host.why and "cleanup of" in host.why
            assert len(attempts) == 3
            helper.assert_not_called()
        else:
            assert host.up
            assert "Init through" in host.how and "activation of" in host.how
            assert attempts[3:] == [pc.DofHost.CLSID]
            helper.assert_called_once_with("dof.dll", "powershell")
            host.send("E", 190, 1)
    finally:
        host.finish()
    if not cleanup_fails:
        assert fallback.got == [("E", 190, 1)]


def test_dof_host_falls_back_to_vpx109_libdof_when_legacy_com_absent(monkeypatch):
    pc = pytest.importorskip("padcontroller")
    monkeypatch.setitem(sys.modules, "win32com", SimpleNamespace(client=SimpleNamespace(Dispatch=Mock(side_effect=OSError("no COM")))))
    monkeypatch.setitem(sys.modules, "win32com.client", sys.modules["win32com"].client)
    monkeypatch.setattr(pc, "dof_dll_candidates", lambda: [])
    fake_libdof = FakeDOF()
    helper = Mock(return_value=fake_libdof)
    monkeypatch.setattr(pc, "_LibDofProcess", helper)
    monkeypatch.setattr(pc, "libdof_base_dir", lambda: r"C:\VPX109")
    monkeypatch.setattr(pc, "_vpx_10_9_info", lambda: ([r"C:\VPX109"], "", "", "", ""))
    host = pc.DofHost("test_rom", "x.vpx", libdof_dlls=[r"C:\VPX109\plugins\dof\dof64.dll"])
    try:
        assert host.up
        assert "libdof" in host.how
        helper.assert_called_once_with(r"C:\VPX109\plugins\dof\dof64.dll", r"C:\VPX109")
        host.send("E", 200, 128)
    finally:
        host.finish()
    assert fake_libdof.got == [("E", 200, 128)]


class FakeB2S:
    def __init__(self):
        self.got = []

    def B2SSetIllumination(self, name, value):
        self.got.append((name, value))


def _bridge(tmp_path, kit):
    pc = pytest.importorskip("padcontroller")
    b = pc.Bridge()
    b.set_game("metallica_spike")
    b._read_cabinet(_tables(tmp_path), kit=kit)
    return pc, b


def test_metallica_uses_the_mag_sensor_node_for_coffin_inputs_and_coils(tmp_path, monkeypatch):
    pc = pytest.importorskip("padcontroller")
    monkeypatch.setattr(pc, "USER_MAPS", str(tmp_path))
    mapping = pc.VpxMap("metallica_spike")
    for sam, spike in ((57, 89), (58, 90), (59, 91), (63, 101), (64, 88)):
        assert mapping.switch_id(sam) == mapping.switch_id(1000 + spike) == spike
    assert mapping.coil(51) == (10, 1)
    assert mapping.coil(52) == (10, 0)


def test_metallica_bridge_reports_the_requested_magnet_mode(tmp_path, monkeypatch):
    pc = pytest.importorskip("padcontroller")
    monkeypatch.setattr(pc, "USER_MAPS", str(tmp_path))
    bridge = pc.Bridge()
    bridge.set_game("metallica_spike")

    class Rig:
        def led_path(self):
            return "padled"

        def sw_path(self):
            return "padsw"

    bridge.rig = Rig()
    data = bytearray(pc.READ_N)
    data[:4] = b"PLED"
    struct.pack_into("<I", data, pc.coilmap.STEP_READ, 3)
    monkeypatch.setattr(pc, "read_block", lambda path, size: data if path == "padled" else None)
    for version, expected in ((8, 0), (9, 3)):
        struct.pack_into("<I", data, 4, version)
        bridge._poll_once()
        assert bridge.get_mech(1) == expected
    struct.pack_into("<I", data, pc.coilmap.STEP_READ, 0)
    bridge._poll_once()
    assert bridge.get_mech(1) == 0


def _data(pc, levels):
    data = bytearray(pc.READ_N)
    for (node, idx), v in levels.items():
        data[20 + node * 96 + idx] = v
    return bytes(data)


def test_bridge_sends_the_buttons_to_dof_as_e_events(tmp_path):
    kit = padcabinet.update({}, dof_start=190, dof_lockdown=191)
    pc, b = _bridge(tmp_path, kit)
    dof = FakeDOF()
    assert b.dof_init("mtl_180h", "x.vpx", factory=lambda: dof)
    b._poll_dof(_data(pc, {(1, 2): 255, (1, 5): 120}))      # start lit, lockdown red
    b._poll_dof(_data(pc, {(1, 2): 255, (1, 5): 120}))      # unchanged: nothing again
    b._poll_dof(_data(pc, {(1, 7): 40}))                    # start out, lockdown blue
    b.dof_finish()
    e = [g for g in dof.got if g[0] == "E"]
    assert e == [("E", 190, 255), ("E", 191, 120), ("E", 190, 0), ("E", 191, 40)]
    # no numbers set: no E events at all
    pc, b = _bridge(tmp_path / "2", {})
    dof = FakeDOF()
    b.dof_init("mtl_180h", "x.vpx", factory=lambda: dof)
    b._poll_dof(_data(pc, {(1, 2): 255}))
    b.dof_finish()
    assert not [g for g in dof.got if g[0] == "E"]


def _coil_data(pc, fires):
    """A padled block with coil (node, idx) fired `fires[(node, idx)]` times."""
    import coilmap
    data = bytearray(pc.READ_N)
    for (node, idx), n in fires.items():
        data[coilmap.COIL_OFF + node * 16 + idx] = n
    return bytes(data)


def test_bridge_sends_the_shaker_motor_to_dof(tmp_path):
    """PAD-1460 (Mike St P: "integrate the stern shaker motor activity with the
    DOF shaker motor"): the machine's SHAKER MOTOR - group 5 index 0, node 1
    coil 0 here - goes to DOF as the kit's shaker E event while it runs."""
    kit = padcabinet.update({}, dof_shaker=192)
    pc, b = _bridge(tmp_path, kit)
    assert b.cab_shaker == (1, 0)
    dof = FakeDOF()
    assert b.dof_init("mtl_180h", "x.vpx", factory=lambda: dof)
    t = 100.0
    b._poll_coils(_coil_data(pc, {}), t)                    # first look: nothing fired
    b._poll_dof(_data(pc, {}))
    b._poll_coils(_coil_data(pc, {(1, 0): 1}), t + 0.01)    # the game shakes
    b._poll_dof(_data(pc, {}))
    b._poll_dof(_data(pc, {}))                              # still on: nothing again
    b._poll_coils(_coil_data(pc, {(1, 0): 1}), t + 5)       # the board ended it
    b._poll_dof(_data(pc, {}))
    b.dof_finish()
    assert [g for g in dof.got if g[0] == "E"] == [("E", 192, 0), ("E", 192, 1), ("E", 192, 0)]
    # another coil firing is no shake
    pc, b = _bridge(tmp_path / "2", kit)
    dof = FakeDOF()
    b.dof_init("mtl_180h", "x.vpx", factory=lambda: dof)
    b._poll_coils(_coil_data(pc, {}), t)
    b._poll_coils(_coil_data(pc, {(1, 1): 1}), t + 0.01)
    b._poll_dof(_data(pc, {}))
    b.dof_finish()
    assert [g for g in dof.got if g[0] == "E"] == [("E", 192, 0)]
    # no shaker number set: nothing sent; a title with no shaker: nothing to send
    pc, b = _bridge(tmp_path / "3", {})
    dof = FakeDOF()
    b.dof_init("mtl_180h", "x.vpx", factory=lambda: dof)
    b._poll_coils(_coil_data(pc, {}), t)
    b._poll_coils(_coil_data(pc, {(1, 0): 1}), t + 0.01)
    b._poll_dof(_data(pc, {}))
    b.dof_finish()
    assert not [g for g in dof.got if g[0] == "E"]
    pc = pytest.importorskip("padcontroller")
    b = pc.Bridge()
    b.set_game("metallica_spike")
    coil5 = DEVICE_XY + "coil      KNOCKER                                0     0   30   30    5     0  -      x\n"
    b._read_cabinet(_tables(tmp_path / "4", device=coil5), kit=kit)
    assert b.cab_shaker is None


def test_bridge_lights_the_backglass_bulbs_with_backbox_gi(tmp_path):
    kit = padcabinet.set_bulbs({}, "metallica_spike", ["g1", "g2"])
    pc, b = _bridge(tmp_path, kit)
    fake = FakeB2S()
    assert b.b2s_attach(fake, direct=True)
    b._poll_b2s(_data(pc, {}))                              # never lit yet: the backglass as B2S has it
    assert fake.got == []
    b._poll_b2s(_data(pc, {(0, 0): 200}))
    b._poll_b2s(_data(pc, {(0, 0): 180}))                   # still on: nothing again
    b._poll_b2s(_data(pc, {}))
    b.b2s_finish()
    assert fake.got == [("g1", 1), ("g2", 1), ("g1", 0), ("g2", 0)] and b.b2s is None
    # bulbs named for another title only: none set
    pc, b = _bridge(tmp_path / "2", padcabinet.set_bulbs({}, "jaws_le", ["g1"]))
    fake = FakeB2S()
    b.b2s_attach(fake, direct=True)
    b._poll_b2s(_data(pc, {(0, 0): 200}))
    b.b2s_finish()
    assert fake.got == []


def test_controller_com_hands_the_backglass_over(tmp_path):
    pc = pytest.importorskip("padcontroller")
    ctl = pc.PadController.__new__(pc.PadController)
    ctl.bridge = pc.Bridge()
    ctl.props = {}
    seen = []
    ctl.bridge.b2s_attach = lambda obj: seen.append(obj) or True
    ctl.bridge.b2s_finish = lambda: seen.append("finish")
    assert ctl._get("padb2s", ("b2s",)) is True
    assert ctl._get("padb2s", (None,)) is False
    assert ctl._get("padb2sfinish", ()) is None
    assert seen == ["b2s", "finish"]


def test_controller_statement_calls_leave_the_scripts_variables_alone():
    # PAD-1496: pywin32 writes a call's return value into the first variable a
    # VBScript statement call passes (by reference). `Controller.PadB2S PadB2S`
    # left PadB2S = True, so an original table's DOF went to PAD.Controller and
    # was dropped; `Controller.PadDOF "E", DOFevent, 1` left DOFevent Null.
    # Proven under cscript against the registered controller: an empty tuple
    # writes nothing back, and VBScript sets PROPERTYGET when it uses the result.
    pc = pytest.importorskip("padcontroller")
    ctl = pc.PadController.__new__(pc.PadController)
    ctl.bridge = pc.Bridge()
    ctl.props = {}
    ctl.bridge.b2s_attach = lambda obj: True
    M, G, P = pc.DISPATCH_METHOD, pc.DISPATCH_PROPERTYGET, pc.DISPATCH_PROPERTYPUT
    assert ctl._dynamic_("PadB2S", 0, M, ["b2s"]) == ()                # Controller.PadB2S PadB2S
    assert ctl._dynamic_("PadB2S", 0, M | G, ["b2s"]) is True          # ok = Controller.PadB2S(PadB2S)
    assert ctl._dynamic_("PadDOF", 0, M, ["E", 141, 1]) == ()
    assert ctl._dynamic_("Switch", 0, P, [1062, True]) == ()           # Controller.Switch(sw) = True
    assert ctl._dynamic_("Switch", 0, M | G, [1062]) is True           # x = Controller.Switch(1062)
    anything = pc._Anything()
    assert anything._dynamic_("Value", 0, P, ["volume", 5]) == ()
    assert anything._dynamic_("Value", 0, M | G, ["volume"]) == 0
    assert anything._dynamic_("Value", 0, M, ["volume"]) == ()


def test_controller_release_lets_go_of_the_run_b2s_and_dof():
    # PAD-1496: a table released without PadB2SFinish (no exit sub) kept the
    # controller process up for good, B2S.Server's thread a live COM reference,
    # and any DOF it hosted held the cabinet's devices for the next table
    pc = pytest.importorskip("padcontroller")
    ctl = pc.PadController.__new__(pc.PadController)
    ctl.bridge = b = pc.Bridge()
    ctl.props = {}
    got = []

    class FakeB2S:
        def B2SSetData(self, n, v):
            got.append(("data", n, v))

    class FakeDof:
        up = True

        def finish(self):
            got.append("dof finish")

    assert b.b2s_attach(FakeB2S(), direct=True)
    b.dof = FakeDof()
    b.running = True
    b.stop = lambda: got.append("stop") or setattr(b, "running", False)
    host = b.b2s
    ctl.__del__()
    assert got == ["stop", "dof finish"]
    assert b.b2s is None and b.dof is None and not host.up
    ctl.__del__()                                   # a second release does nothing more
    assert got == ["stop", "dof finish"]


def test_patch_and_setup_write_the_res(tmp_path, monkeypatch):
    import padlaunch
    import padvpx
    import vpxsetup
    kit_path = tmp_path / "kit.json"
    monkeypatch.setattr(padlaunch, "KIT", str(kit_path))
    tables = tmp_path / "tables"
    tables.mkdir()
    for name in ("Jaws (PAD).vpx", "Godzilla (PAD).vpx"):
        (tables / name).write_bytes(b"")
    (tables / "Jaws (PAD).directb2s").write_text('<DirectB2SData><Bulb Name="g1"/></DirectB2SData>',
                                                encoding="utf-8")
    got = vpxsetup.set_cabinet({"backglass": 2, "dof_start": 190}, tables_dir=str(tables), mons=MONS)
    assert got["cabinet"]["backglass"] == 2 and got["cabinet"]["dof_start"] == 190
    assert [m["n"] for m in got["cabinet"]["screens"]] == [1, 2, 3]
    assert got["cabinet"]["suggested"] == {"start": 190, "lockdown": 191, "shaker": 192, "strips": 200}
    # only the table with a backglass beside it gets a .res
    assert (tables / "Jaws (PAD).res").exists() and not (tables / "Godzilla (PAD).res").exists()
    assert json.load(open(kit_path))["cabinet"]["backglass"] == 2
    assert vpxsetup.table_bulbs("Jaws (PAD).vpx", "jaws_le", tables_dir=str(tables)) == {
        "names": ["g1"], "chosen": [], "backglass": "Jaws (PAD).directb2s"}
    assert vpxsetup.set_bulbs("jaws_le", ["g1"])["chosen"] == ["g1"]
    assert vpxsetup.table_bulbs("Jaws (PAD).vpx", "jaws_le", tables_dir=str(tables))["chosen"] == ["g1"]
    assert vpxsetup.table_bulbs("Godzilla (PAD).vpx", "godzilla_le", tables_dir=str(tables))["names"] == []
    # the patch step: the same .res, never in the patch's way
    (tables / "Jaws (PAD).res").unlink()
    said = padvpx.cabinet_res(str(tables / "Jaws (PAD).vpx"), mons=MONS)
    assert (tables / "Jaws (PAD).res").exists() and "screen 2" in said[0]
    assert padvpx.cabinet_res(str(tables / "nowhere" / "x.vpx"), mons=MONS)[0].startswith("backglass screen not set")
    src = open(os.path.join(VPX, "padvpx.py"), encoding="utf-8").read()
    assert src.index("b2s = copy_backglass(table_path, out)") < src.index("for line in cabinet_res(out):")


_HARNESS = r'''
Class FakeB2S
	Public Sub Run : WScript.Echo "run" : End Sub
	Public Sub [Stop] : WScript.Echo "stop" : End Sub
	Public Property Let B2SName(v) : WScript.Echo "name" : End Property
End Class
Class FakePad
	Public Sub PadB2S(o) : WScript.Echo "handed " & TypeName(o) : End Sub
	Public Sub PadB2SFinish : WScript.Echo "taken" : End Sub
End Class
Dim Controller, NoB2S, ForceOff, VPBuildVersion, cGameName
VPBuildVersion = 10800 : ForceOff = 0 : cGameName = "metallica_spike"
Function PadNewB2S
	If NoB2S Then Err.Raise 429, "x", "ActiveX component can't create object" : Exit Function
	Set PadNewB2S = New FakeB2S
End Function
Function Setting(s, k)
	If k = "ForceDisableB2S" Then Setting = ForceOff Else Setting = 0
End Function
'''


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                    reason="runs PADSPIKE2.vbs under cscript")
@pytest.mark.parametrize("pre, want", [
    ("Set Controller = New FakePad", ["name", "run", "handed", "FakeB2S", "taken", "stop"]),
    ("Set Controller = New FakePad : NoB2S = True", ["taken"]),     # no B2S: nothing handed
    ("Set Controller = New FakePad : ForceOff = 1", ["taken"]),
    ("", ["name", "run", "stop"]),                                   # an older controller: as before
])
def test_padspike2_hands_b2s_to_the_controller(tmp_path, pre, want):
    import subprocess
    sysvbs = open(os.path.join(VPX, "PADSPIKE2.vbs"), encoding="utf-8").read()
    sysvbs = sysvbs.replace('CreateObject("B2S.Server")', "PadNewB2S")
    (tmp_path / "sys.vbs").write_text(sysvbs, encoding="latin-1")
    vbs = tmp_path / "t.vbs"
    vbs.write_text("\n".join([_HARNESS,
                              'ExecuteGlobal CreateObject("Scripting.FileSystemObject").OpenTextFile("%s").ReadAll'
                              % str(tmp_path / "sys.vbs"), pre, "PadStartB2S", "PadStopB2S"]), encoding="latin-1")
    env = dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path))
    r = subprocess.run(["cscript", "//nologo", str(vbs)], capture_output=True, text=True, timeout=60, env=env)
    if "Loading your settings failed. (Access is denied." in r.stdout + r.stderr:
        pytest.skip("Windows Script Host is blocked in this session")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not r.stderr.strip(), r.stdout + r.stderr
    assert r.stdout.split() == want


class FakeB2SData(FakeB2S):
    def B2SSetData(self, number, value):
        self.got.append(("E", number, value))


def test_bridge_sends_the_shaker_through_b2s_without_a_dof_of_its_own(tmp_path, wait_for_output):
    """PAD-1480 (Mike St P: E192 mapped to the shaker, nothing on Jaws): an
    original table PAD drives keeps its DOF inside B2S.Server, PAD hosts none,
    so the cabinet's E events go to B2S.Server as B2SSetData (controller.vbs's
    own DOF sub), each change once; with PAD's own DOF up they go there only."""
    kit = padcabinet.update({}, dof_shaker=192, dof_start=190)
    pc, b = _bridge(tmp_path, kit)
    fake = FakeB2SData()
    assert b.b2s_attach(fake, direct=True)
    t = 100.0
    b._poll_coils(_coil_data(pc, {}), t)
    b._poll_b2s_dof(_data(pc, {}))
    b._poll_coils(_coil_data(pc, {(1, 0): 1}), t + 0.01)    # the game shakes
    b._poll_b2s_dof(_data(pc, {(1, 2): 255}))               # and lights start
    b._poll_b2s_dof(_data(pc, {(1, 2): 255}))               # unchanged: nothing again
    b._poll_coils(_coil_data(pc, {(1, 0): 1}), t + 5)       # the board ended it
    b._poll_b2s_dof(_data(pc, {(1, 2): 255}))
    wait_for_output(lambda: len(fake.got) >= 5)
    b.b2s_finish()
    assert fake.got == [("E", 190, 0), ("E", 192, 0), ("E", 190, 255), ("E", 192, 1),
                        ("E", 192, 0), ("E", 190, 0)]
    # nothing set: nothing sent through B2S either
    pc, b = _bridge(tmp_path / "2", {})
    fake = FakeB2SData()
    b.b2s_attach(fake, direct=True)
    b._poll_coils(_coil_data(pc, {}), t)
    b._poll_coils(_coil_data(pc, {(1, 0): 1}), t + 0.01)
    b._poll_b2s_dof(_data(pc, {(1, 2): 255}))
    b.b2s_finish()
    assert fake.got == []


def test_poll_routes_cabinet_events_to_one_dof_only():
    import padcontroller as pc
    from unittest.mock import Mock

    bridge = pc.Bridge()
    bridge.dof = Mock(up=True)
    bridge.b2s = Mock(up=True)
    bridge._poll_dof = Mock()
    bridge._poll_b2s = Mock()
    bridge._poll_b2s_dof = Mock()
    bridge._poll_cabinet(b"")
    bridge._poll_dof.assert_called_once_with(b"")
    bridge._poll_b2s.assert_called_once_with(b"")
    bridge._poll_b2s_dof.assert_not_called()
    bridge.dof.up = False
    bridge._poll_cabinet(b"")
    bridge._poll_b2s_dof.assert_called_once_with(b"")


@pytest.mark.parametrize("native_dof", [False, True])
def test_cabinet_dof_retires_remapped_events_and_recovers_after_output_loss(
        tmp_path, monkeypatch, native_dof, wait_for_output):
    pc, bridge = _bridge(tmp_path, padcabinet.update({}, dof_start=190))
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    bridge.rig = SimpleNamespace(led_path=lambda: "padled", sw_path=lambda: "padsw")
    bridge.sw_ids = {(1, 0): 1}
    frame = bytearray(_data(pc, {(1, 2): 255}))
    struct.pack_into("<II", frame, 0, pc.coilmap.PADLED_MAGIC, 9)
    led = Mock(return_value=bytes(frame))
    monkeypatch.setattr(pc, "read_block", lambda path, _n: led() if path == "padled" else None)

    if native_dof:
        sink = FakeDOF()
        bridge.map.dof_lamps = {1: [(1, 2)]}
        assert bridge.dof_init("mtl_180h", "x.vpx", factory=lambda: sink)
        bridge.dof_send("E", 910, 1)  # An event driven by the script, outside cabinet mappings.
    else:
        sink = FakeB2SData()
        assert bridge.b2s_attach(sink, direct=True)
    try:
        bridge._poll_once()
        bridge.cab["dof_start"] = 400
        bridge._poll_once()
        wait_for_output(lambda: ("E", 400, 255) in sink.got)

        # A short read failure keeps the live level. A longer loss clears it once.
        led.return_value = None
        bridge._poll_once()
        clock.return_value += bridge.OUTPUT_LOSS_GRACE_S / 2
        led.return_value = bytes(frame)
        bridge._poll_once()
        led.return_value = None
        bridge._poll_once()
        clock.return_value += bridge.OUTPUT_LOSS_GRACE_S * 2
        bridge._poll_once()
        bridge._poll_once()
        wait_for_output(lambda: ("E", 400, 0) in sink.got)
        led.return_value = bytes(frame)
        bridge._poll_once()
        bridge._poll_once()
        wait_for_output(lambda: sink.got.count(("E", 400, 255)) >= 2)
    finally:
        bridge.dof_finish()
        bridge.b2s_finish()
    expected = [("E", 190, 255), ("E", 190, 0), ("E", 400, 255), ("E", 400, 0), ("E", 400, 255)]
    if native_dof:
        expected.insert(0, ("E", 910, 1))
        expected.insert(4, ("E", 910, 0))
        assert [event for event in sink.got if event[0] == "L"] == [("L", 1, 1), ("L", 1, 0), ("L", 1, 1)]
    else:
        expected.append(("E", 400, 0))
    assert [event for event in sink.got if event[0] == "E"] == expected
