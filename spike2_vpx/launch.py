"""Play a saved pairing from an exported launch script or another front end."""

import argparse
from base64 import b64decode
from pathlib import Path
import sys

if __package__ in (None, ""):
    # Run as a script by Play-Spike2Vpx.ps1: import from the application folder.
    # The bundled Python does not search the script's folder, so sys.path[0] can
    # be its standard library. Drop only this folder, and add the application's.
    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [str(_HERE.parent), *(entry for entry in sys.path if Path(entry).resolve() != _HERE)]


def play(card, table, title=None, *, vpx_arguments=None, vr=None):
    from spike2_vpx import vpmu_library
    from spike2_vpx.player import Game, Player, matches_saved_path
    from spike2_vpx_setup import Setup

    setup = Setup()
    try:
        try:
            vpmu_library.refresh(setup)
        except (OSError, ValueError, RuntimeError):
            setup.log.warning("Could not read the installed VPMU library catalog.", exc_info=True)
        player = Player(setup)
        # Exported pairings follow the library, including later changes to the saved set.
        game = next((row for row in player.library()
                     if (not title or row.title == title)
                     and matches_saved_path(card, row.image, row.source_card)
                     and matches_saved_path(table, row.vpmu_table)), None)
        if game is None:
            if not title or Path(card).suffix.lower() == ".zip":
                raise ValueError("Restore the game in the library and export it again.")
            game = Game(title, str(card), vpmu_table=str(table))
        for warning in player.preflight(game):
            print(warning, file=sys.stderr, flush=True)
        return player.play(game, lambda message, _: print(message, flush=True),
                           vpx_arguments=vpx_arguments, vr=vr)
    finally:
        for handler in setup.log.handlers:
            handler.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--card", type=Path, required=True, help="Paired card image or ROM ZIP")
    parser.add_argument("--table", type=Path, required=True, help="Paired VPMU .vpx table")
    parser.add_argument("--app-game", help="Game title recorded in an exported launch script")
    parser.add_argument("--vr", action="store_true", help="Play in VR")
    parser.add_argument("--vpx-arguments-base64", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if sys.platform != "win32":
            raise RuntimeError("This launcher requires Windows.")
        arguments = (b64decode(args.vpx_arguments_base64, validate=True).decode("utf-8")
                     if args.vpx_arguments_base64 is not None else None)
        return play(args.card, args.table, args.app_game, vpx_arguments=arguments,
                    vr=True if args.vr else None)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"SPIKE 2 VPX: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
