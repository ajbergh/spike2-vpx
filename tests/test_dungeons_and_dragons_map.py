"""The bundled Dungeons & Dragons LE map loads and stays out of the patch flow."""

from pathlib import Path
import sys

RIG = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu"
sys.path[:0] = [str(RIG), str(RIG / "vpx")]
import padcontroller as pc  # noqa: E402
import padvpx  # noqa: E402

MAP = RIG / "vpx" / "dungeons_and_dragons_le.vpxmap.json"


def load():
    m = pc.VpxMap("dungeons_and_dragons_le")
    m.load(str(MAP))
    return m


def test_map_loads_with_coils_lamps_and_mechs():
    m = load()
    assert m.coil(1) == (8, 1) and m.coil(48) == (8, 5) and m.coil(46) == (8, 0)
    assert m.game_on == (40, [(8, 5), (8, 0)])
    assert m.leds(1808) == [(8, 8), (8, 9), (8, 10)] and 1808 in m.rgb_groups
    assert m.mechs == {0: (10, 0), 1: (10, 1)}
    assert set(m.raw_lamp_rewrite.values()) <= {(n, i) for n in (8, 9) for i in range(100)}
    assert m.cabinet["start"] == 1036 and m.cabinet["left_flipper"] == 1059


def test_map_is_not_offered_for_patching():
    info = padvpx.maps()["dungeons_and_dragons_le"]
    assert info["detect"] == [] and not padvpx.fitting("x.vpx", "LoadVPM Dungeons Dragons")


def test_native_boot_seats_the_trough_from_the_map():
    import native_card
    from types import SimpleNamespace

    boot = native_card.boot_switches_for(SimpleNamespace(boot_switches=""), "dungeons_and_dragons_le")
    assert dict(item.split("=") for item in boot.split(","))["trough"] == "71+70+69+68+67+66"
    assert "interlock=33" in boot


def test_self_loading_table_script_counts_as_prepared():
    import play_spike2

    assert play_spike2.patched_script('Const cGameName="dungeons_and_dragons_le"\nExecuteGlobal GetTextFile("PADSPIKE2.vbs")')
