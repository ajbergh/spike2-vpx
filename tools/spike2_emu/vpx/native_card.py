"""Derive the UnSpike launch profile from a Windows-local SPIKE 2 card."""

from dataclasses import asdict, dataclass
from hashlib import file_digest, md5, sha256
import json
import os
from pathlib import Path
import posixpath
import re
import struct
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic

import padlaunch

# padlaunch adds the rig's analysis tools to sys.path.
import devicexy
import nbdir
import nbobjs
import nodecensus
import parts
import swelf
import swstruct
import swtable
import valsite


TESTED_BUILDS = Path(__file__).with_name("native-tested-builds.json")
AVENGERS_1_12_0_ELF_SHA256 = "60b34adb52bad5589ff6c4e3578df7dd59060f085a476b055048041c2ad9f053"
DUNGEONS_AND_DRAGONS_LE_ELF_SHA256 = "2696f6800b4f192bf3edb5d5978a0bcd5bce474ea02f2952deeace5d90926a64"
METALLICA_1_05_0_ELF_SHA256 = "164b7f3f45e9e2a7a5e36e7a7f84c2e53da1c9d366f92c21eb5b1f8ceedb7550"
UNTESTED_CARD_BUILD = "Untested card build"
PROFILE_SCHEMA = 11


COMMON_ENV = {
    "LD_PRELOAD": "/opt/unspike/lib/hwshim.so",
    "PAD_SEGV_REPORT": "1",
    "PAD_THREAD_ENTRY": "1",
    "PAD_AUDIO_UNGATE": "1",
    "PAD_SW_SHM": "/dev/shm/padsw",
    "PAD_LED_SHM": "/dev/shm/padled",
    "PAD_GL_W": "1360",
    "PAD_GL_H": "768",
    "PAD_VID": "1",
    "PAD_SWAP_VBLANKS": "2",
    "HOME": "/root",
    "LANG": "C.UTF-8",
    "PAD_BALL_FEED": "0",
    "PAD_AUTO_ATTRACT": "0",
}


@dataclass(frozen=True)
class CardProfile:
    game: str
    root_part: int
    boot_part: int
    games_part: int
    game_path: str
    elf_sha256: str
    env: dict
    node_identities: str
    test_card: bool
    boot_switches: str = ""
    guarded_adjustments: str = ""
    fallback_switch_table: str = ""
    device_table: str = ""

    @property
    def build_label(self):
        return _build_label(self.game, elf=self.elf_sha256)


def _build_label(game, *, elf=None, size=None, image_md5=None):
    try:
        catalog = json.loads(TESTED_BUILDS.read_text(encoding="utf-8"))
        if catalog["schema"] == 1:
            for tested in catalog["builds"]:
                if tested["game"] != game:
                    continue
                match = elf and tested.get("elf_sha256") == elf
                if match or (image_md5 and (tested.get("size"), tested.get("md5")) == (size, image_md5)):
                    return f"Tested card build {tested['code_version']}"
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return UNTESTED_CARD_BUILD


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as pending:
        try:
            json.dump(data, pending)
            pending.close()
            Path(pending.name).replace(path)
        finally:
            Path(pending.name).unlink(missing_ok=True)


def _label_path(data, identity):
    digest = sha256(json.dumps(identity, ensure_ascii=True).encode()).hexdigest()
    return data / "native" / "card-labels" / (digest + ".json")


def card_label(card, game, data):
    try:
        identity = _card_identity(Path(card).resolve())
        info = json.loads(_label_path(data, identity).read_text(encoding="utf-8"))
        return _build_label(game, size=identity[1], image_md5=info["md5"])
    except (OSError, ValueError, TypeError, KeyError):
        return _build_label(game)


def hash_image(card, data, progress, cancelled):
    card = Path(card).resolve()
    identity = _card_identity(card)
    output = _label_path(data, identity)
    if output.is_file():
        return
    digest = md5(usedforsecurity=False)
    done = 0
    started = next_update = monotonic()
    with card.open("rb") as stream:
        while not cancelled() and (chunk := stream.read(4 * 1024 * 1024)):
            digest.update(chunk)
            done += len(chunk)
            now = monotonic()
            if now >= next_update:
                progress(done, identity[1])
                next_update = now + 0.25
    if not cancelled() and done == identity[1] and _card_identity(card) == identity:
        _write_json(output, {"md5": digest.hexdigest(), "seconds": round(monotonic() - started, 3)})


def boot_switches_for(profile, title):
    """Fill missing boot inputs from the selected prepared table's wiring."""
    switches = dict(item.split("=", 1) for item in profile.boot_switches.split(",") if item)
    mapping = padlaunch.table_map(title)
    cabinet = mapping.get("cabinet", {})
    interlock = cabinet.get("coin_door_interlock", 0)
    if type(interlock) is int and 1000 < interlock < 1256:
        switches.setdefault("interlock", str(interlock - 1000))
    shadow_trough = mapping.get("trough", {})
    holds = mapping.get("switch_holds", {})
    ids = shadow_trough.get("switches") or holds.get("trough") or []
    count = shadow_trough.get("balls", holds.get("balls", 6))
    if isinstance(ids, list) and type(count) is int and 0 < count <= 6:
        trough = [str(sid) for sid in ids[:count] if type(sid) is int and 0 < sid < 256]
        if trough:
            switches.setdefault("trough", "+".join(trough))
    return ",".join(f"{key}={value}" for key, value in switches.items())


def engine_environment(profile):
    env = COMMON_ENV | profile.env
    if profile.game == "avengers_infinity_le" and profile.elf_sha256 == AVENGERS_1_12_0_ELF_SHA256:
        # Registry autodetection reports 128.1.64 for node 1 on this build.
        # Keep its derived 1.42.0 identity to avoid the crashing firmware-update path.
        env["PAD_NB_HEXREG"] = "0"
    if profile.game == "dungeons_and_dragons_le" and profile.elf_sha256 == DUNGEONS_AND_DRAGONS_LE_ELF_SHA256:
        # Live firmware discovery can crash during startup. Use the SD-card identities.
        env["PAD_NB_HEXREG"] = "0"
    if profile.game == "metallica_spike" and profile.elf_sha256 == METALLICA_1_05_0_ELF_SHA256:
        # The game populates these globals at boot. The shim reads and validates
        # the live entries, including cabinet wiring and individual switch polarity.
        env.update(PAD_SW_STRUCT="0x06fd6628", PAD_SW_COUNT="0x07011650")
    return env


ENGINE_EXE = "s2v-engine.exe" if os.name == "nt" else "s2v-engine"   # Linux: linux-engine/


def engine_command(runtime, card, profile, upper, scratch, mains_hz=60, fallback_table_dir=None, *, guest_index=None, companion=None):
    if mains_hz not in (50, 60):
        raise ValueError("Mains frequency must be 50 or 60 Hz.")
    guest_game = f"/games/{profile.game}"
    env = engine_environment(profile)
    if guest_index:
        # The shared guest contains the plugins, without a helper process or a
        # card registry. Scan in-process and keep the cache local to this run.
        env.update(GST_REGISTRY_FORK="no", GST_REGISTRY="/tmp/registry.bin",
                   GST_PLUGIN_SYSTEM_PATH="/usr/lib/gstreamer-0.10")
    source = (["--rom-index", str(guest_index), str(card), str(companion)] if guest_index else [
        "--card", str(card), "--root-part", str(profile.root_part), "--boot-part", str(profile.boot_part),
        "--part", f"{profile.games_part}:{profile.game_path}:{guest_game}"])
    return [
        str(runtime / ENGINE_EXE), *source,
        "--overlay", f"{runtime / 'runtime' / 'guest'}:/opt/unspike",
        *(("--overlay", f"{fallback_table_dir}:/dump/tables/{profile.game}")
          if fallback_table_dir is not None else ()),
        "--upper", str(upper), "--volatile", str(scratch),
        "--mains-hz", str(mains_hz),
        *(("--switches", profile.boot_switches) if profile.boot_switches else ()),
        "--clearenv",
        *(arg for key, value in env.items() for arg in ("--env", f"{key}={value}")),
        "--cwd", guest_game, "--display", "--no-activate", "--", "./game",
    ]


class CardReader:
    def __init__(self, runtime, card):
        self.engine = runtime / ENGINE_EXE
        self.card = card

    def _inspect(self, partition, action, path, output=subprocess.PIPE):
        try:
            result = subprocess.run(
                [str(self.engine), "--inspect-card", str(self.card), str(partition), action, path],
                cwd=self.engine.parent, stdout=output, stderr=subprocess.PIPE, timeout=90,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"The SPIKE 2 VPX runtime could not inspect card partition {partition}.") from exc
        if result.returncode in (3, 4):
            return None
        if result.returncode:
            detail = result.stderr.decode("utf-8", "replace").strip()
            raise ValueError(f"Could not {action} {path} in card partition {partition}. {detail}")
        return result.stdout if output == subprocess.PIPE else True

    def entries(self, partition, path="/"):
        data = self._inspect(partition, "list", path)
        return {entry[1:].decode("utf-8", "surrogateescape"): chr(entry[0])
                for entry in (data or b"").split(b"\0") if entry}

    def resolve(self, partition, path, tree):
        seen = set()
        while path not in seen and len(seen) < 40:
            seen.add(path)
            link = self._inspect(partition, "link", path)
            if not link:
                return path
            target = link.decode("utf-8", "surrogateescape")
            path = posixpath.normpath(tree.rstrip("/") + target if target.startswith("/")
                                      else posixpath.join(posixpath.dirname(path), target))
        raise ValueError(f"Card partition {partition} contains a symlink loop at {path}.")

    def extract(self, partition, path, tree, dest):
        path = self.resolve(partition, path, tree)
        with dest.open("wb") as output:
            if self._inspect(partition, "read", path, output) is None:
                raise ValueError(f"Could not read {path} in card partition {partition}.")


def _layout(card, game, reader):
    boot_part = root_part = None
    candidates = []
    primary = parts.table(card)
    partitions = primary + [record[:4] for record in parts.logical(card)]
    for index, kind, _, _ in partitions:
        if kind in parts.FAT_TYPES and index <= 4 and boot_part is None:
            boot_part = index
        if kind not in parts.LINUX_TYPES:
            continue
        entries = reader.entries(index)
        if index <= 4 and root_part is None and {"lib", "usr"} <= entries.keys() and "spk" not in entries:
            root_part = index
        trees = [""] + sorted(
            (name for name, kind in entries.items() if kind == "5" and parts.MULTI_SUBDIR.fullmatch(name)),
            key=lambda name: int(name[3:]),
        )
        for subdir in trees:
            tree = "/" + subdir
            contents = reader.entries(index, tree) if subdir else entries
            if "spk" not in contents:
                continue
            names = [game] if game else sorted(contents)
            for name in names:
                if (contents.get(name) != "5" or name in ("spk", "lost+found")
                        or parts.MULTI_SUBDIR.fullmatch(name) or not re.fullmatch(r"[A-Za-z0-9_-]+", name)):
                    continue
                path = tree.rstrip("/") + "/" + name
                if "game" in reader.entries(index, path):
                    candidates.append((index, tree, path))
    if root_part is None:
        raise ValueError("Could not derive root_part from the SPIKE 2 card.")
    if boot_part is None:
        raise ValueError("Could not derive boot_part from the SPIKE 2 card.")
    if not candidates:
        raise ValueError(f"Could not derive games_part and game directory for {game or 'a mapped title'}.")
    return root_part, boot_part, candidates[0]


def identify_game(runtime, card, game=None):
    card = Path(card).resolve(strict=True)
    if parts.spike3(card)[0]:
        raise ValueError("This is a SPIKE 3 card. Choose a SPIKE 2 SD-card image.")
    reader = CardReader(Path(runtime).resolve(), card)
    try:
        _, _, (_, _, path) = _layout(card, game, reader)
    except SystemExit as exc:
        raise ValueError(str(exc)) from exc
    return posixpath.basename(path)


def _check_cancelled(cancelled):
    if cancelled and cancelled():
        raise RuntimeError("The native launch was cancelled.")


def _writable_span(elf):
    """Bytes from the lowest to the highest writable PT_LOAD address (hwshim's finder skips >= 64 MiB)."""
    with open(elf, "rb") as stream:
        data = stream.read(0x1000)
    phoff, = struct.unpack_from("<I", data, 0x1C)
    phentsize, phnum = struct.unpack_from("<HH", data, 0x2A)
    lo = hi = None
    for i in range(phnum):
        p_type, _o, vaddr, _pa, _fs, memsz, flags = struct.unpack_from("<IIIIIII", data, phoff + i * phentsize)
        if p_type == 1 and flags & 2:
            lo = vaddr if lo is None else min(lo, vaddr)
            hi = vaddr + memsz if hi is None else max(hi, vaddr + memsz)
    return 0 if lo is None else hi - lo


def _analysis(elf, game, hexdir, *, cancelled=None):
    env = {"PAD_GAME": game}
    _check_cancelled(cancelled)
    try:
        base = nbobjs.find_base(elf)
    except (ValueError, IndexError, AssertionError, struct.error) as exc:
        raise ValueError(f"Could not derive PAD_NB_OBJS from the {game} ELF.") from exc
    # Some guests have no node object array.
    if base:
        env["PAD_NB_OBJS"] = f"0x{base:08x}"
    _check_cancelled(cancelled)
    try:
        validation = valsite.sites(valsite.read_code(elf))
    except (ValueError, struct.error):
        validation = None
    if validation:
        env.update(PAD_VAL_MOD=f"0x{validation[0]:06x}", PAD_VAL_AUD=f"0x{validation[1]:06x}")
    _check_cancelled(cancelled)
    # Only titles whose writable segment the shim's by-shape finder cannot scan (64 MiB or more) need the
    # globals; elsewhere the finder's table is the one the shim reads correctly (D&D LE: swstruct's struct
    # makes the shim read entry[] 8 bytes off and no switch reaches the game).
    try:
        switch_globals = swstruct.find_globals(elf) if _writable_span(elf) >= 0x4000000 else None
    except (ValueError, IndexError, AssertionError, struct.error):
        switch_globals = None
    if switch_globals:
        env.update(PAD_SW_STRUCT=f"0x{switch_globals[0]:08x}",
                   PAD_SW_COUNT=f"0x{switch_globals[1]:08x}")
    _check_cancelled(cancelled)
    identity = hexdir / "node_ident.txt"
    directory = []
    try:
        boards = {}
        rows, skipped = nbdir.derive(elf, hexdir, boards, directory=directory)
        nbdir.emit(rows, skipped, elf, identity, boards=boards)
    except (ValueError, SystemExit, struct.error):
        rows = []
        directory = []
    _check_cancelled(cancelled)
    try:
        counts, _, _ = nodecensus.census(game, elf)
    except (ValueError, SystemExit, struct.error):
        counts = {}
    _check_cancelled(cancelled)
    dir_node_ids = {rec["node"] for rec in directory} if directory else None
    switches = swelf.rows(elf, game, nodes=dir_node_ids)
    switch_nodes = {}
    for _, _, node, _, _ in switches:
        switch_nodes[node] = switch_nodes.get(node, 0) + 1
    identities = {row[0] for row in rows}
    silent, _ = nodecensus.silent_nodes(counts, switch_nodes, identities)
    optional = nodecensus.optional_node4_in(directory)
    silent = set(silent) | (optional - identities)
    env.update(PAD_NB_SILENT=",".join(map(str, sorted(silent))),
               PAD_NB_SILENT_FF=",".join(map(str, sorted(optional & silent))) or "0")
    if rows:
        env["PAD_NB_IDENT"] = "/unspike/node_ident.txt"
    # Only entry-table-verified IDs are runtime switch IDs; device-array fallback
    # indices (e.g. Aerosmith 1.16.0) would hold the wrong switches once padsw maps.
    id_switches = swelf.rows(elf, game, nodes=dir_node_ids, require_ids=True)
    initial = {}
    for sid, _, _, _, name in id_switches:
        if not 0 < sid < 256:
            continue
        name = name.strip().upper()
        if name in ("COIN DOOR INTERLOCK", "COIN DOOR POWER INTERLOCK"):
            initial.setdefault("interlock", []).append(str(sid))
        elif re.fullmatch(r"TROUGH [1-9][0-9]*", name):
            initial.setdefault("trough", []).append(str(sid))
    boot_switches = ",".join(key + "=" + "+".join(ids) for key, ids in initial.items())
    fallback_switch_table = ""
    if not switch_globals and len(switches) >= 16:
        fallback_switch_table = swtable.text(game, switches, str(elf),
                                             source=swtable.SOURCE_BINARY_NO_DUMP)
    return env, identity.read_text(encoding="ascii") if rows else "", boot_switches, fallback_switch_table


def _guarded_adjustments(elf):
    try:
        from mechguard import TIMED_PLUNGER, _read

        ids, hold, table = _read(elf.read_bytes())
        address, stride = table
    except (ImportError, ValueError, RuntimeError, TypeError, KeyError, IndexError, struct.error):
        return ""
    rows = [(index, name, 1) for index, name in ids.items()]
    if hold:
        index, maximum = hold
        rows.append((index, TIMED_PLUNGER, maximum))
    return "".join(f"{address + index * stride:x} {name} {maximum}\n" for index, name, maximum in rows)


def _card_identity(card):
    info = card.stat()
    return [str(card), info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino]


def _profile_key(identity, game):
    return sha256(json.dumps([PROFILE_SCHEMA, nbdir.HEADER, identity, game], ensure_ascii=True).encode()).hexdigest()


def derive_profile(runtime, card, title, cache=None, *, cancelled=None):
    runtime = Path(runtime).resolve()
    card = Path(card).resolve(strict=True)
    game = padlaunch.game_for(title)
    if not padlaunch.table_map(title) or not re.fullmatch(r"[A-Za-z0-9_-]+", game):
        raise ValueError(f"No SPIKE 2 VPX table map was found for {title}.")
    identity = _card_identity(card)
    saved = None
    if cache is not None:
        cache = Path(cache)
        saved = cache / (_profile_key(identity, game) + ".json")
        try:
            cached = json.loads(saved.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and isinstance(cached.get("device_table"), str):
                cached.pop("switch_table", None)  # Discard the old static wiring.
                profile = CardProfile(**cached)
                if (isinstance(profile.node_identities, str) and profile.node_identities
                        and isinstance(profile.env, dict) and profile.env.get("PAD_NB_IDENT")):
                    return profile
        except (OSError, ValueError, TypeError):
            pass
    _check_cancelled(cancelled)
    spike3, reason = parts.spike3(card)
    if spike3:
        raise ValueError(f"SPIKE 3 cards are unsupported. {reason}.")
    reader = CardReader(runtime, card)
    try:
        root, boot, (games, tree, path) = _layout(card, game, reader)
    except SystemExit as exc:
        raise ValueError(str(exc)) from exc
    _check_cancelled(cancelled)
    config = reader._inspect(root, "read", parts.SELECTOR_CONF) or b""
    with TemporaryDirectory(prefix="spike2-card-") as folder:
        work = Path(folder)
        elf = work / "game"
        reader.extract(games, path + "/game", tree, elf)
        _check_cancelled(cancelled)
        with elf.open("rb") as stream:
            header = stream.read(20)
            if header[:6] != b"\x7fELF\x01\x01" or header[18:20] != b"\x28\x00":
                raise ValueError(f"The game executable for {game} is not a 32-bit ARM ELF.")
            stream.seek(0)
            digest = file_digest(stream, "sha256").hexdigest()
        hexdir = work / "firmware"
        hexdir.mkdir()
        for name in reader.entries(games, path):
            if re.fullmatch(r"[A-Za-z0-9_-]+\.hex", name):
                target = hexdir / name
                if name.startswith("magsensornode-"):
                    reader.extract(games, path + "/" + name, tree, target)
                else:
                    target.touch()  # The node analysis uses the firmware filename for these boards.
        env, nodes, boot_switches, fallback_switch_table = _analysis(elf, game, hexdir, cancelled=cancelled)
        _check_cancelled(cancelled)
        guarded_adjustments = _guarded_adjustments(elf)
        _check_cancelled(cancelled)
        try:
            devices = devicexy.build(game, elf_path=elf)
            device_table = devicexy.text(game, devices, None, devicexy.PF_W, devicexy.PF_H, elf)
        except (OSError, ValueError, IndexError, AssertionError, struct.error, SystemExit) as exc:
            padlaunch.log(f"Could not derive cabinet devices for {game}: {exc}")
            device_table = ""
        _check_cancelled(cancelled)
    if _card_identity(card) != identity:
        raise ValueError("The card image changed during profile derivation. Retry with a stable image.")
    profile = CardProfile(game, root, boot, games, path, digest, env, nodes,
                          parts.images_conf_testcard(config.decode("utf-8", "replace")), boot_switches,
                          guarded_adjustments, fallback_switch_table, device_table)
    # A failed identity derivation should be retried on the next launch.
    if saved is not None and nodes:
        _write_json(saved, asdict(profile))
    return profile
