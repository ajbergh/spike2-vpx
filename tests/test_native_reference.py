"""Golden checks of native card profiles against UnSpike's pinned roms.ini."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "spike2_emu" / "vpx"))
sys.path.insert(0, str(ROOT / "tools" / "native-engine"))
import check_card_profile as reference_check  # noqa: E402
import native_card  # noqa: E402
import nbdir  # noqa: E402  (native_card puts the rig's analysis tools on sys.path)
import padlaunch  # noqa: E402

COMMON, BUILDS = reference_check.load_reference()
#: roms.ini titles with no SPIKE 2 VPX table map in this kit. Native play refuses them, as WSL play does.
UNMAPPED = {"venom_pro", "stranger_things_le", "jaws_pro"}


def profile_from(reference, tmp_path):
    """A CardProfile carrying the reference's values, with nodes written by nbdir.emit."""
    nodes = ""
    if reference["nodes"]:
        rows = [(nid, kind, 0, part, 0, variant, firmware, "1.0.0", f"{kind}.hex", False, partno)
                for nid, kind, part, variant, firmware, partno in sorted(reference["nodes"])]
        out = tmp_path / f"{reference['id']}-node_ident.txt"
        nbdir.emit(rows, [(4, 9, "fixture")], "game", str(out), src="fixture source", boards={1: (1, "Node 1 name")})
        nodes = out.read_text(encoding="ascii")
    env = dict(reference["env"])
    if nodes:
        env["PAD_NB_IDENT"] = "/unspike/node_ident.txt"
    switches = ",".join(f"{role}={'+'.join(map(str, sorted(ids)))}"
                        for role, ids in reference["switches"].items() if role in ("interlock", "trough"))
    return native_card.CardProfile(reference["game"], reference["root_part"], reference["boot_part"],
                                   reference["games_part"], f"/{reference['game']}", "elf", env, nodes,
                                   False, switches)


def test_reference_covers_the_pinned_builds():
    assert len(BUILDS) == 28
    for build in BUILDS.values():
        assert len(build["md5"]) == 32 and int(build["md5"], 16) >= 0
        assert build["size"] > 7 * 1024**3
        assert build["env"]["PAD_GAME"] == build["game"]
        assert {build["root_part"], build["boot_part"], build["games_part"]} <= set(range(1, 16))


def test_launcher_common_env_matches_reference():
    assert reference_check.common_env_differences(COMMON) == {}
    # Prepared VPX runs also turn off the ball feeder and autoattract.
    assert native_card.COMMON_ENV.keys() - COMMON.keys() == {"PAD_BALL_FEED", "PAD_AUTO_ATTRACT"}


def test_every_mapped_reference_title_reaches_profile_derivation():
    titles = {path.name[:-len(suffix)] for suffix in (".vpxmap.json", ".shadow.json")
              for path in Path(padlaunch.HERE).glob("*" + suffix)}
    mapped = {padlaunch.game_for(title) for title in titles if padlaunch.table_map(title)}
    unmapped = {build["game"] for build in BUILDS.values()} - mapped
    assert unmapped <= UNMAPPED


def test_tested_builds_agree_with_reference_identity():
    tested = json.loads(native_card.TESTED_BUILDS.read_text(encoding="utf-8"))["builds"]
    for build in tested:
        match = reference_check.find_reference(BUILDS, build["size"], build["md5"])
        if match:
            assert match["game"] == build["game"]
            assert match["id"] == f"{build['game']}-{build['code_version']}"


@pytest.mark.parametrize("profile_id", sorted(BUILDS))
def test_reference_values_round_trip_through_comparison(profile_id, tmp_path):
    reference = BUILDS[profile_id]
    rows = reference_check.compare(profile_from(reference, tmp_path), reference)
    assert [row for row in rows if row[1] not in ("match",)] == []


@pytest.mark.parametrize("profile_id", sorted(BUILDS))
def test_engine_command_carries_the_upstream_launcher_env(profile_id, tmp_path):
    reference = BUILDS[profile_id]
    args = native_card.engine_command(tmp_path / "rt", tmp_path / "card.raw", profile_from(reference, tmp_path),
                                      tmp_path / "upper", tmp_path / "volatile")
    env = dict(args[i + 1].split("=", 1) for i, arg in enumerate(args) if arg == "--env")
    expected = COMMON | reference["env"]
    if reference["nodes"]:
        expected["PAD_NB_IDENT"] = "/unspike/node_ident.txt"
    assert {key: env.get(key) for key in expected} == expected
    assert args[args.index("--root-part") + 1] == str(reference["root_part"])
    assert args[args.index("--boot-part") + 1] == str(reference["boot_part"])
    assert args[args.index("--part") + 1] == f"{reference['games_part']}:/{reference['game']}:/games/{reference['game']}"
    assert args.index("--clearenv") < args.index("--env")


@pytest.mark.parametrize(("game", "elf_sha256", "expected"), [
    ("avengers_infinity_le", native_card.AVENGERS_1_12_0_ELF_SHA256, "0"),
    ("avengers_infinity_le", "a" * 64, None),
    ("batman66", native_card.AVENGERS_1_12_0_ELF_SHA256, None),
    ("dungeons_and_dragons_le", native_card.DUNGEONS_AND_DRAGONS_LE_ELF_SHA256, "0"),
    ("dungeons_and_dragons_le", "a" * 64, None),
    ("batman66", native_card.DUNGEONS_AND_DRAGONS_LE_ELF_SHA256, None),
])
def test_engine_command_uses_derived_firmware_identity_for_affected_builds(
    game, elf_sha256, expected, tmp_path,
):
    profile = native_card.CardProfile(game, 2, 1, 3, f"/{game}", elf_sha256, {}, "node=1\n", False)
    args = native_card.engine_command(tmp_path, tmp_path / "card.raw", profile,
                                      tmp_path / "upper", tmp_path / "volatile")
    env = dict(args[i + 1].split("=", 1) for i, arg in enumerate(args) if arg == "--env")
    assert env.get("PAD_NB_HEXREG") == expected


@pytest.mark.parametrize(("game", "elf_sha256", "expected"), [
    ("metallica_spike", native_card.METALLICA_1_05_0_ELF_SHA256, ("0x06fd6628", "0x07011650")),
    ("metallica_spike", "a" * 64, (None, None)),
    ("batman66", native_card.METALLICA_1_05_0_ELF_SHA256, (None, None)),
])
def test_engine_command_configures_live_metallica_switch_table(game, elf_sha256, expected, tmp_path):
    profile = native_card.CardProfile(game, 2, 1, 3, f"/{game}", elf_sha256, {}, "", False)
    args = native_card.engine_command(tmp_path, tmp_path / "card.raw", profile,
                                      tmp_path / "upper", tmp_path / "volatile")
    env = dict(args[i + 1].split("=", 1) for i, arg in enumerate(args) if arg == "--env")
    assert (env.get("PAD_SW_STRUCT"), env.get("PAD_SW_COUNT")) == expected
    assert "PAD_SW_TABLE" not in env


def test_metallica_cached_profile_discards_static_switch_wiring(tmp_path):
    game = "metallica_spike"
    profile = native_card.CardProfile(game, 2, 1, 3, f"/{game}",
                                      native_card.METALLICA_1_05_0_ELF_SHA256,
                                      {"PAD_NB_IDENT": "/unspike/node_ident.txt"},
                                      "node=1 type=pinnode\n", False)
    card = tmp_path / "card.raw"
    card.touch()
    identity = native_card._card_identity(card.resolve())
    key = native_card._profile_key(identity, game)
    cached = dict(asdict(profile), switch_table="34 0 0 19 LOCKDOWN BUTTON\n")
    (tmp_path / f"{key}.json").write_text(json.dumps(cached), encoding="utf-8")
    assert native_card.derive_profile(tmp_path, card, game, cache=tmp_path) == profile


def test_comparison_reports_each_disagreement(tmp_path):
    reference = BUILDS["batman66-1.14.0"]
    good = profile_from(reference, tmp_path)
    env = dict(good.env, PAD_NB_OBJS="0x0086a87c", PAD_NB_SILENT="2", PAD_NB_SILENT_FF="0")
    env.pop("PAD_VAL_AUD")
    nodes = good.node_identities.replace("node=24 type=lcdnode", "node=24 type=pinnode")
    bad = replace(good, games_part=4, env=env, node_identities=nodes, boot_switches="trough=68+69")
    status = {row[0]: row[1] for row in reference_check.compare(bad, reference)}
    assert status["games_part"] == "differ"
    assert status["PAD_NB_OBJS"] == "differ"
    assert status["PAD_NB_SILENT"] == "differ"
    assert status["PAD_NB_SILENT_FF"] == "differ"
    assert status["PAD_VAL_AUD"] == "not derived"
    assert status["nodes"] == "differ" and status["node 24"] == "detail"
    assert status["switches.trough"] == "differ"
    assert status["switches.interlock"] == "not derived"
    assert status["PAD_VAL_MOD"] == "match"


def test_comparison_normalizes_padding_and_empty_node_lists(tmp_path):
    reference = BUILDS["godzilla_le-1.16.0"]
    profile = profile_from(reference, tmp_path)
    profile = replace(profile, env=dict(profile.env, PAD_NB_OBJS="0x7bceb0", PAD_VAL_MOD="0x007d6c1c",
                                        PAD_NB_SILENT_FF=""))
    assert all(row[1] == "match" for row in reference_check.compare(profile, reference))


def test_cli_reports_missing_reference_without_deriving(tmp_path, monkeypatch, capsys):
    card = tmp_path / "card.raw"
    card.write_bytes(b"\0" * 1024)
    monkeypatch.setattr(native_card, "derive_profile",
                        lambda *a, **k: pytest.fail("derivation should not run"))
    assert reference_check.main(["--runtime", str(tmp_path), "--card", str(card)]) == 2
    assert "isn't in the pinned roms.ini" in capsys.readouterr().out


def test_cli_compares_a_derived_profile(tmp_path, monkeypatch, capsys):
    reference = BUILDS["godzilla_le-1.16.0"]
    card = tmp_path / "card.raw"
    card.write_bytes(b"\0")
    derived = profile_from(reference, tmp_path)
    monkeypatch.setattr(native_card, "derive_profile", lambda runtime, path, title: derived)
    args = ["--runtime", str(tmp_path), "--card", str(card), "--reference", reference["id"]]
    assert reference_check.main(args) == 0
    assert "matches the reference" in capsys.readouterr().out
    monkeypatch.setattr(native_card, "derive_profile",
                        lambda runtime, path, title: replace(derived, root_part=3))
    assert reference_check.main(args) == 1
