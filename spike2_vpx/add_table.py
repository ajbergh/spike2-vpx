"""Review a game and its files before committing a new library pairing."""

from dataclasses import dataclass, replace
from pathlib import Path

from spike2_vpx import standalone, versions, vpmu, vpmu_install
from spike2_vpx.player import Game, file_of_type


def inputs(game, table):
    sidecar = table.with_suffix(".vbs")
    return (vpmu.signature(Path(game.image)), vpmu.signature(table),
            vpmu.signature(sidecar) if sidecar.is_file() else None)


@dataclass(frozen=True)
class Review:
    game: Game
    table: Path
    rom: str
    report: str
    signatures: tuple
    existing: Game | None


def existing_pairing(player, game):
    return next((row for row in player.library() if row.title == game.title
                 and Path(row.image) == Path(game.image)), None)


def require_player(player):
    """The player checks that need no game, so they can run before a slow import."""
    exe = player.setup.vpx_executable()
    if not exe:
        raise ValueError("Choose a VPX 10.9 BGFX x64 player in VPX & plugins.")
    vpmu_install.require_complete(player.setup.data, exe)
    return exe


def check_player(player, table, key):
    exe = require_player(player)
    args = standalone.arguments(player.setup.data, exe, player.vpx_arguments())
    vpmu.runtime(exe, args, key, table, data=player.setup.data)
    return exe


def review(player, image, table, progress, expected="", expected_game=""):
    table = file_of_type(table, ".vpx")
    require_player(player)
    saved = next((row for row in player.library() if Path(row.image) == Path(image)), None)
    if expected:
        game, _ = player.prepare_image(image, saved, progress=progress, expected_set=expected)
    else:
        game, _ = player.prepare_image(image, saved, progress=progress)
    if expected_game and game.name != expected_game:
        raise ValueError(f"The catalog selection requires {expected_game}. The image contains {game.name}.")
    old = existing_pairing(player, game)
    if old:
        if old.imported_set != game.imported_set:
            raise ValueError("The saved ROM ZIP now identifies a different set. Choose another file.")
        game = replace(old, image_version=game.image_version or old.image_version,
                       source_card=old.source_card or game.source_card)
    signatures = inputs(game, table)
    selected = vpmu.canonical_set(expected)
    if selected and game.imported_set and selected != game.imported_set:
        raise ValueError(f"Selected set {expected} does not match {game.imported_set}.")
    exe = check_player(player, table, game.imported_set)

    def report(message, _playing):
        progress(message)

    try:
        rom, aside = vpmu.pairing_set(table, game.title, game.imported_set)
    except versions.VersionMismatch as mismatch:
        mismatch.game = game  # The wizard offers the version choices for it.
        raise
    if selected and selected != rom.name:
        raise ValueError(f"Selected set {expected} does not match the table's {rom.name}.")
    home = player.rom_home(game)
    local = table.parent / "pinmame/roms"
    local_set = local / (rom.name + ".zip")
    if local_set.is_file():
        progress("Verifying the table's local ROM set…")
        vpmu.inspect_set(local_set, rom.name)
    key = player.prepare_vpmu_rom(game, home, report, rom).name
    if rom.version:
        game = replace(game, image_version=rom.version)
    details = f"Table script matches VPMU set {key}."
    if local_set.is_file():
        details += f"\nVerified the table's local ROM set at {local_set}."
    elif local.is_dir():
        action = "link the verified ROM" if game.imported_set else "prepare a copy"
        details += f"\nPlay will {action} in {local}."
    if selected and key != selected:
        raise ValueError(f"Selected set {expected} does not match the prepared set {key}.")
    if signatures != inputs(game, table):
        raise ValueError("A source file changed during review. Check the files again.")
    if aside:
        details = (f"{table.with_suffix('.vbs').name} was made for another version and will be set aside "
                   f"when you save.\n{details}")
    elif signatures[2]:
        details = f"Using the external script {table.with_suffix('.vbs').name}.\n{details}"
    return Review(game, table, key, f"✓ VPX ready ({exe.name})\n✓ VPMU installed\n✓ Table matches your game\n\n{details}", signatures, old)


def finish(player, plan):
    game, table = plan.game, plan.table
    if inputs(game, table) != plan.signatures or existing_pairing(player, game) != plan.existing:
        raise ValueError("Files or the library changed after review. Check the files again.")
    check_player(player, table, plan.rom)
    prepared = player.prepare_table(game, table, plan.rom)
    player.save(prepared)
    return prepared
