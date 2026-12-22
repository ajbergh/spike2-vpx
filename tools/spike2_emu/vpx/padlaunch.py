#!/usr/bin/env python3
"""Shared game map, card, settings and logging helpers."""

import fnmatch
import json
import os
from pathlib import Path
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.dirname(HERE)
if RIG not in sys.path:
    sys.path.insert(0, RIG)

DATA_ROOT = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Spike2Vpx")
KIT = os.path.join(DATA_ROOT, "vpx.json")
USER_MAPS = os.path.join(DATA_ROOT, "maps")
LOG = os.path.join(DATA_ROOT, "logs", "play", "controller.log")
CONTROLLER_RUN = "Controller run:"
BOARD = os.path.join(DATA_ROOT, "rig-board")


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s launch: %s\n" % (time.strftime("%H:%M:%S"), msg))
    except OSError:
        pass


# ---------------------------------------------------------------- the kit --

def kit_load():
    try:
        with open(KIT, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def kit_save(d):
    os.makedirs(os.path.dirname(KIT), exist_ok=True)
    tmp = KIT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, sort_keys=True)
    os.replace(tmp, KIT)


def remember_card(title, card):
    d = kit_load()
    d.setdefault("cards", {})[title] = card
    kit_save(d)


def _version_key(path):
    """`rush_le-1_19_0.Release.16G.sdcard.raw` -> (1, 19, 0): newest last.
    A Spike 1 card's two parts (`GOT_LE-1_37.iso`) or dots
    (`transformers_pin-1.0.18.iso`) read the same way (PAD-943)."""
    m = re.search(r"-(\d+)[._](\d+)(?:[._](\d+))?", os.path.basename(path))
    return tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)


def read_table_map(path, *, base_directory=None):
    """Overlay a map's top-level fields on an optional sibling shadow map.

    The base must provide its own wiring. A variant field replaces the
    corresponding base value in full, including dictionaries and lists.
    """
    with open(path, encoding="utf-8-sig") as file:
        mapping = json.load(file)
    if not isinstance(mapping, dict):
        raise ValueError("Expected a VPX map object.")
    base = mapping.pop("base_map", None)
    if base is None:
        return mapping
    if not isinstance(base, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+\.shadow\.json", base):
        raise ValueError("A shared VPX map must name a sibling shadow map.")
    base_path = Path(path).with_name(base)
    if base_directory is not None and not base_path.exists():
        base_path = Path(base_directory) / base
    with base_path.open(encoding="utf-8-sig") as file:
        wiring = json.load(file)
    if not isinstance(wiring, dict) or "base_map" in wiring:
        raise ValueError("A shared VPX base map must contain its own wiring.")
    if "table" not in mapping and isinstance(wiring.get("table"), dict):
        # A variant shares wiring, but needs its own player qualification.
        wiring["table"].pop("vpx_compatibility", None)
    return {**wiring, **mapping}


def table_map(title):
    """Look up a SPIKE 2 map in the user directory, then the bundled kit."""
    if title:
        for directory in (USER_MAPS, HERE):
            for suffix in (".vpxmap.json", ".shadow.json"):
                try:
                    m = read_table_map(os.path.join(directory, title + suffix))
                    if (m.get("platform") or "spike2").lower() == "spike2":
                        return m
                except (OSError, ValueError):
                    pass
    return {}


def encoder_lamp_env(mapping):
    """Map's optional encoder_lamps -> the responder's adapter wiring."""
    entries = []
    for motor, led in mapping.items():
        if motor == "_":
            continue
        node, index = (int(n) for n in motor.split(","))
        if (not isinstance(led, list) or len(led) != 2 or any(type(n) is not int for n in led)
                or not (0 <= node < 16 and 0 <= index < 256 and 0 <= led[0] < 16 and 0 <= led[1] < 64)):
            raise ValueError("encoder_lamps needs node,motor -> [node, LED] within Spike 1 slots")
        entries.append("%d,%d:%d,%d" % (node, index, *led))
    return ";".join(entries)


def game_for(title):
    """A table variant's native game; maps without game keep their title."""
    game = table_map(title).get("game")
    return game if isinstance(game, str) and game else title


def matches_saved_path(path, *saved_paths):
    """Exports use resolved paths, but the library can retain junctions or symlinks."""
    target = Path(path).resolve()
    return any(saved and Path(saved).resolve() == target for saved in saved_paths)


def shared_card(game, card):
    """Resolve a legacy map's exact RAW reference through the saved pairing.

    The pairing and its history change atomically. Keeping the original kit
    registration lets Restore cards undo the redirect without editing maps.
    """
    if Path(card).suffix.lower() != ".raw":
        return card
    try:
        saved = json.loads((Path(DATA_ROOT) / "setup.json").read_text(encoding="utf-8"))
        for row in saved.get("games", ()):
            if (isinstance(row, dict) and row.get("title") == game and row.get("native_pack")
                    and row.get("imported_set") and row.get("source_card")
                    and matches_saved_path(card, row["source_card"]) and Path(row["image"]).suffix.lower() == ".zip"):
                return row["image"]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return card


def card_for(title, platform="spike2"):
    """Find the SPIKE 2 card image for this title."""
    env = os.environ.get("PAD_VPX_CARD")
    if env and os.path.isfile(env):
        return env
    kit = kit_load()
    game = game_for(title)
    for key in dict.fromkeys((title, game)):
        card = (kit.get("cards") or {}).get(key)
        if card and platform == "spike2":
            card = shared_card(game, card)
        if card and os.path.isfile(card):
            return card
    for lib in libraries(platform, kit):
        pattern = "%s-*.sdcard.raw" % game.lower()
        found = [os.path.join(lib, name) for name in sorted(os.listdir(lib))
                 if fnmatch.fnmatchcase(name.lower(), pattern)]
        if found:
            # of one version, the stock Release build over a custom one beside
            # it (turtles_pro-1_59_0.1987-upscaled tied with the Release and
            # was taken - PAD-811); `padvpx card` names a custom one
            card = max(found, key=lambda p: (_version_key(p), ".Release." in os.path.basename(p)))
            return shared_card(game, card) if platform == "spike2" else card
    return None


def libraries(platform="spike2", kit=None):
    """Return the configured SPIKE 2 card folders in search order."""
    kit = kit_load() if kit is None else kit
    out = []
    env = os.environ.get("PAD_VPX_LIBRARY")
    if env:
        out.append(env)
    per = (kit.get("libraries") or {}).get(platform)
    if per:
        out.append(per)
    lib = kit.get("library")
    if lib:
        out.append(lib)
    return [d for d in out if os.path.isdir(d)]


def card_places(title, platform="spike2"):
    kit = kit_load()
    libs = libraries(platform, kit)
    return ("PAD_VPX_CARD, vpx.json cards[%s]%s, the librar%s %s"
            % (title, "" if not (kit.get("cards") or {}).get(title) else " (missing file)",
               "y" if len(libs) < 2 else "ies", ", ".join(libs) if libs else
               os.environ.get("PAD_VPX_LIBRARY") or kit.get("library") or "(none set)"))


def win_python():
    """`python.exe` beside the interpreter running us, for the sound bridge."""
    if sys.platform != "win32":
        return None
    d = os.path.dirname(sys.executable)
    for name in ("python.exe",):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None
