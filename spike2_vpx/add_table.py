"""Review a game and its files before committing a new library pairing."""

from dataclasses import dataclass, replace
from pathlib import Path

from spike2_vpx import payloads, platforms, standalone, vpmu, vpmu_install, vpmu_patch
from spike2_vpx.player import Game, file_of_type


READY = "VPMU · Pair a ready-made table"
CONVERT = "VPMU · Convert an original table"
UNSPIKE = "UnSpike · Prepare or pair a table"


def inputs(game, table):
    sidecar = table.with_suffix(".vbs")
    return (vpmu.signature(Path(game.image)), vpmu.signature(table),
            vpmu.signature(sidecar) if sidecar.is_file() else None)


class MapAvailable(ValueError):
    def __init__(self, suggestion):
        self.suggestion = suggestion
        super().__init__("Automatic detection found no map. " + suggestion[1] +
                         "\nExperimental conversion. Check the revision and test gameplay before switching.")


@dataclass(frozen=True)
class Options:
    fades: bool = False
    link: bool = False
    script: bool = False
    mapping: Path | None = None
    bundled: tuple[Path, str] | None = None

    def arguments(self):
        return dict(fades=self.fades, link=self.link, mapping=self.mapping)

    def digest(self):
        return payloads.file_sha256(self.mapping) if self.mapping else ""


@dataclass(frozen=True)
class Review:
    game: Game
    table: Path
    mode: str
    rom: str
    report: str
    signatures: tuple
    existing: Game | None
    options: Options = Options()
    map_hash: str = ""


def existing_pairing(player, game):
    return next((row for row in player.library() if row.title == game.title
                 and Path(row.image) == Path(game.image)), None)


def check_player(player, table, key):
    exe = player.setup.vpx_executable(vr=player.setup.vr_wanted())
    if not exe:
        raise ValueError("Choose a VPX 10.9 BGFX x64 player in VPX & plugins.")
    vpmu_install.require_complete(player.setup.data, exe)
    args = standalone.arguments(player.setup.data, exe, player.vpx_arguments())
    vpmu.runtime(exe, args, key, table)
    return exe


def review(player, image, table, mode, progress, expected="", expected_game="", options=Options()):
    if mode not in (READY, CONVERT, UNSPIKE):
        raise ValueError("Choose a table preparation method.")
    table = file_of_type(table, ".vpx")
    saved = next((row for row in player.library() if Path(row.image) == Path(image)), None)
    game, _ = player.prepare_image(image, saved, progress=progress)
    if expected_game and game.name != expected_game:
        raise ValueError(f"The catalog selection requires {expected_game}. The image contains {game.name}.")
    old = existing_pairing(player, game)
    if old:
        if old.imported_set != game.imported_set:
            raise ValueError("The saved ROM ZIP now identifies a different set. Choose another file.")
        game = replace(old, image_version=game.image_version or old.image_version,
                       native_pack=old.native_pack or game.native_pack, source_card=old.source_card or game.source_card)
    signatures = inputs(game, table)
    if mode == UNSPIKE:
        if expected or game.vpmu_only:
            raise ValueError("Standalone sets require VPMU. Import the original card with UnSpike installed.")
        if not player.setup.vpx_executable(vr=player.setup.vr_wanted()):
            raise ValueError("Choose a player in Setup before preparing an UnSpike table.")
        if player.setup.check_native_runtime().state != "Ready":
            raise ValueError("Open Setup to complete the UnSpike runtime checks, or choose VPMU.")
        return Review(replace(game, preferred_engine="unspike"), table, mode, "",
                      "Saving checks the table map and prepares the UnSpike table.", signatures, old)

    game = replace(game, preferred_engine="vpmu")
    if expected and game.imported_set and expected != game.imported_set:
        raise ValueError(f"Selected set {expected} does not match {game.imported_set}.")
    if platforms.external(game.imported_set) and game.imported_set not in vpmu_patch.WPC and mode != READY:
        raise ValueError("This machine requires a ready-made VPMU table.")
    exe = check_player(player, table if mode == READY else None, game.imported_set)
    def report(message, _playing):
        progress(message)
    map_hash = ""
    if mode == CONVERT:
        if options.bundled:
            if platforms.external(game.imported_set) or vpmu_patch.bundled_map(table, game.title) != options.bundled:
                raise ValueError("The bundled map no longer matches. Check the files again.")
            options = replace(options, mapping=options.bundled[0])
        map_hash = options.digest()
        try:
            key, details = vpmu_patch.convert(player, game, table, report, preview=True,
                                              review_script=options.script, **options.arguments())
        except ValueError as error:
            if (not options.mapping and not platforms.external(game.imported_set)
                    and "this table loads no PinMAME system script" in str(error)):
                suggestion = vpmu_patch.bundled_map(table, game.title)
                if suggestion:
                    raise MapAvailable(suggestion) from error
            raise
        if options.bundled:
            details = f"! Experimental · {options.bundled[1]}\n{details}"
        if map_hash != options.digest():
            raise ValueError("The custom map changed during preview. Review it again.")
    else:
        rom = vpmu.table_set(table, game.title, game.imported_set)
        if expected and expected != rom.name:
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
        details = f"Table script matches {key} and loads {platforms.loader(key)}."
        if local_set.is_file():
            details += f"\nVerified the table's local ROM set at {local_set}."
        elif local.is_dir():
            action = "link the verified ROM" if game.imported_set else "prepare a copy"
            details += f"\nPlay will {action} in {local}."
    if expected and key != expected:
        raise ValueError(f"Selected set {expected} does not match the prepared set {key}.")
    if signatures != inputs(game, table):
        raise ValueError("A source file changed during review. Check the files again.")
    if signatures[2]:
        details = f"Using the external script {table.with_suffix('.vbs').name}.\n{details}"
    return Review(game, table, mode, key, f"Player checked · {exe.name}\n{details}", signatures, old,
                  options, map_hash)


def finish(player, plan, progress, choose_map=None, *, save=True):
    game, table = plan.game, plan.table
    if inputs(game, table) != plan.signatures or existing_pairing(player, game) != plan.existing:
        raise ValueError("Files or the library changed after review. Check the files again.")
    if game.uses_vpmu:
        check_player(player, table if plan.mode == READY else None, plan.rom)
    if plan.mode == CONVERT:
        if plan.options.digest() != plan.map_hash:
            raise ValueError("The selected map changed after preview. Review it again.")
        table = vpmu_patch.convert(player, game, table, progress, **plan.options.arguments())
    if game.uses_vpmu:
        vpmu.table_set(table, game.title, plan.rom)
    prepared = player.prepare_table(game, table, progress, choose_map=choose_map)
    if plan.mode == CONVERT:
        prepared = replace(prepared, vpmu_original=str(plan.table))
    if save:
        player.save(prepared)
    return prepared


def save_trial(player, game, previous, signatures):
    if existing_pairing(player, game) != previous or inputs(game, Path(game.vpmu_table)) != signatures:
        raise ValueError("The pairing or files changed during test play. Review the table again.")
    player.save(game)
