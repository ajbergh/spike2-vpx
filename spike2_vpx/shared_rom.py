"""Share an unmodified VPMU set with UnSpike using local card-derived metadata."""

from dataclasses import asdict, dataclass, replace
from hashlib import file_digest
import json
from pathlib import Path
import re
import struct
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from spike2_vpx import storage, vpmu

# Dependencies of the native guest that the VPMU builder can omit.
LIBRARIES = (
    "libasound.so.2", "libgobject-2.0.so.0", "libglib-2.0.so.0",
    "libgstreamer-0.10.so.0", "libgstapp-0.10.so.0", "libgstvideo-0.10.so.0",
    "libffi.so.6", "libgthread-2.0.so.0", "libgmodule-2.0.so.0",
    "libxml2.so.2", "libgstbase-0.10.so.0",
)


# The video bridge intercepts playback only after the game constructs a
# GStreamer 0.10 pipeline. These modules are loaded dynamically, so scanning
# the game's linked libraries alone cannot find them.
GST_DIR = "usr/lib/gstreamer-0.10/"
GST_MODULES = ("libgstcoreelements.so", "libgstisomp4.so", "libmfw_vpu.so")
SONAME = re.compile(r"(?:lib[A-Za-z0-9_+.-]+|ld-linux(?:-armhf)?)\.so(?:\.[0-9]+)*")


def needed_libraries(content):
    """Read DT_NEEDED from a little-endian ELF32, including stripped libraries."""
    try:
        if content[:6] != b"\x7fELF\x01\x01":
            raise ValueError
        start, = struct.unpack_from("<I", content, 28)
        stride, count = struct.unpack_from("<HH", content, 42)
        if stride < 32 or count > 256:
            raise ValueError
        segments = [struct.unpack_from("<5I", content, start + i * stride) for i in range(count)]
        _, offset, _, _, size = next(s for s in segments if s[0] == 2)  # PT_DYNAMIC
        if offset + size > len(content) or size > 65536:
            raise ValueError
        entries = []
        for tag, value in struct.iter_unpack("<II", content[offset:offset + size]):
            if not tag:
                break
            entries.append((tag, value))
        address = next(v for t, v in entries if t == 5)  # DT_STRTAB
        length = next(v for t, v in entries if t == 10)  # DT_STRSZ
        _, base, va, _, _ = next(s for s in segments if s[0] == 1 and
                                  s[2] <= address and address + length <= s[2] + s[4])
        pos = base + address - va
        if pos + length > len(content):
            raise ValueError
        names = []
        for tag, index in entries:
            if tag == 1:
                end = content.index(b"\0", pos + index, pos + length)
                name = content[pos + index:end].decode("ascii")
                if not SONAME.fullmatch(name):
                    raise ValueError
                names.append(name)
        return names
    except (ValueError, struct.error, StopIteration) as exc:
        raise ValueError("Invalid shared library on the source card.") from exc


def digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def guest_path(name, title):
    if (not re.fullmatch(r"[A-Za-z0-9_-]+", title) or "\\" in name or ":" in name
            or any(p in ("", ".", "..") for p in name.split("/"))):
        raise ValueError("Unsafe file path in the shared ROM.")
    if name.startswith("root/"):
        return name[5:]
    if name.startswith("boot/"):
        return "mnt/" + name
    return f"games/{title}/{name}"


def members(archive, title):
    seen = set()
    for item in archive.infolist():
        if item.is_dir():
            continue
        name = guest_path(item.filename, title)
        if name.casefold() in seen or item.compress_type or item.flag_bits & 1:
            raise ValueError("Conflicting, encrypted or compressed shared ROM member.")
        seen.add(name.casefold())
        if len(name.encode("utf-8")) >= 4096 or name.count("/") >= 128 or chr(0) in name:
            raise ValueError("Invalid shared ROM path.")
        yield name, item


def add_libraries(reader, partition, archive, names, pack):
    """Preserve the video pipeline and its dependencies at guest loader paths."""
    pending = list(LIBRARIES) + [GST_DIR + plugin for plugin in GST_MODULES]
    seen = set()
    for lib in pending:
        if lib in seen:
            continue
        seen.add(lib)
        if len(seen) > 128:
            raise ValueError("Too many shared library dependencies on the source card.")
        candidates = (lib,) if lib.startswith(GST_DIR) else ("usr/lib/" + lib, "lib/" + lib)
        existing = next((names[name] for name in candidates if name in names), None)
        if existing:
            if existing.file_size > 32 * 1024 * 1024:
                raise ValueError(f"Oversized shared library {lib}.")
            content = archive.read(existing)
        else:
            for name in candidates:
                target = reader.resolve(partition, "/" + name, "")
                content = reader._inspect(partition, "read", target)
                if content:
                    pack.writestr(ZipInfo(name), content)
                    break
            else:
                raise ValueError(f"Missing {lib}. Keep this game on the original card.")
        pending.extend(needed_libraries(content))


def create_pack(data, runtime, card, rom, profile, source):
    import native_card

    reader = native_card.CardReader(runtime, card)
    directory = data / "native" / "rom-packs"
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temp, ZipFile(rom) as archive:
        names = dict(members(archive, profile.game))
        with archive.open("game") as program:
            if file_digest(program, "sha256").hexdigest() != profile.elf_sha256:
                raise ValueError("The ROM program differs from the original card.")
        path = Path(temp) / "pack.zip"
        with ZipFile(path, "w") as pack:
            manifest = dict(schema=native_card.PROFILE_SCHEMA, profile=asdict(profile),
                            rom=digest(rom), source=source, video_pipeline=1)
            pack.writestr(ZipInfo("profile.json"), json.dumps(manifest))
            add_libraries(reader, profile.root_part, archive, names, pack)
        key = digest(path)
        destination = directory / (key + ".zip")
        if not destination.exists():
            vpmu.publish(path, destination)
        if digest(destination) != key:
            raise ValueError("UnSpike companion verification failed.")
        return key


@dataclass(frozen=True)
class Guest:
    profile: object
    pack: Path
    rom: Path
    manifest: dict
    key: str

    def stage(self, directory, cancelled):
        """Index stored ZIP ranges for UnSpike without copying any payload."""
        before = vpmu.signature(self.rom), vpmu.signature(self.pack)
        if digest(self.pack) != self.key or digest(self.rom) != self.manifest["rom"]:
            raise ValueError("Shared ROM or companion changed. Restore the card and migrate again.")
        target = directory / "guest.idx"
        with ZipFile(self.rom) as archive, ZipFile(self.pack) as pack, target.open("xb") as index:
            index.write(b"S2VZIP01")
            extras = [(item.filename, item) for item in pack.infolist() if item.filename != "profile.json"]
            plugins = {GST_DIR + plugin for plugin in GST_MODULES}
            if any(name not in plugins and not (
                    name.rpartition("/")[0] in ("lib", "usr/lib") and SONAME.fullmatch(name.rpartition("/")[2]))
                   for name, _ in extras):
                raise ValueError("Unexpected UnSpike companion library.")
            seen = set()
            for which, container, entries in ((0, archive, members(archive, self.profile.game)), (1, pack, extras)):
                for name, item in entries:
                    if cancelled():
                        raise RuntimeError("Shared ROM launch cancelled.")
                    if (name.casefold() in seen or item.compress_type or item.flag_bits & 1
                            or item.compress_size != item.file_size):
                        raise ValueError("Invalid stored shared ROM member.")
                    seen.add(name.casefold())
                    # ZipFile.open checks the local header, name and overlapping ranges.
                    # The next byte is the payload, including for ZIP64 local headers.
                    with container.open(item):
                        offset = container.fp.tell()
                    path = ("/" + name).encode("utf-8")
                    index.write(struct.pack("<BQQH", which, offset, item.file_size, len(path)))
                    index.write(path)
        if before != (vpmu.signature(self.rom), vpmu.signature(self.pack)):
            raise ValueError("The shared files changed while indexing. Retry the launch.")
        return target


def check_save_path(data, profile):
    # The Windows engine creates a temporary NVRAM file before publishing a save.
    upper = data.resolve() / "native/saves" / profile.game / profile.elf_sha256
    temporary = upper / "data" / f"nvram-{profile.game}.bin.tmp"
    if len(str(temporary).encode("utf-16-le")) // 2 >= 260:
        raise ValueError("UnSpike cannot write NVRAM at this path. Use a shorter application data path.")


def guest(data, game, *, rebuilding=False):
    import native_card

    if not re.fullmatch("[0-9a-f]{64}", game.native_pack):
        raise ValueError("Missing UnSpike companion ID.")
    path = data / "native/rom-packs" / (game.native_pack + ".zip")
    if not path.is_file() or digest(path) != game.native_pack:
        raise ValueError("Missing or changed UnSpike companion. Restore the original card.")
    with ZipFile(path) as pack:
        manifest = json.loads(pack.read("profile.json"))
    profile = native_card.CardProfile(**manifest["profile"])
    if (manifest["schema"] != native_card.PROFILE_SCHEMA or profile.game != game.title
            or not re.fullmatch(r"[A-Za-z0-9_-]+", profile.game)
            or not re.fullmatch(r"[a-f0-9]{64}", profile.elf_sha256)):
        raise ValueError("Incompatible UnSpike companion. Restore the card and migrate again.")
    if not rebuilding and manifest.get("video_pipeline") != 1:
        raise ValueError("This UnSpike companion lacks video plugins. In VPMU batch, load library cards, "
                         "select this game and choose Share ROMs to rebuild it from the original card.")
    check_save_path(data, profile)
    return Guest(profile, path, Path(game.image), manifest, game.native_pack)


def switch(player, old, new):
    from spike2_vpx.player import game_from_row

    def change(settings):
        rows = settings.get("games", [])
        matches = [r for r in rows if game_from_row(r) == old]
        if len(matches) != 1 or any(r is not matches[0] and Path(r["image"]) == Path(new.image)
                                    for r in rows if game_from_row(r)):
            raise ValueError("Library changed or destination already paired. Review Games.")
        changes = {k: getattr(new, k) for k in ("image", "imported_set", "source_card", "native_pack")}
        matches[0].update(changes, image_version=new.image_version)
        for row in settings.get("pairing_history", []):
            if (prior := game_from_row(row)) and prior.title == old.title and Path(prior.image) == Path(old.image):
                row.update(changes, image_version=new.image_version)
        return True

    player.setup.update_settings(change)
    return new


def rebuild_companion(player, game, runtime, progress):
    data = player.setup.data
    old = guest(data, game, rebuilding=True)
    source = Path(game.source_card)
    if not source.is_file() or vpmu.signature(source) != old.manifest["source"]:
        raise ValueError("Original source missing or changed. Restore the card and share it again.")
    before = vpmu.signature(old.rom)
    if digest(old.rom) != old.manifest["rom"]:
        raise ValueError("Shared ROM changed. Restore the card and share it again.")

    def rebuild(card):
        progress("Rebuilding UnSpike media libraries from the original card…")
        return create_pack(data, runtime, card, old.rom, old.profile, old.manifest["source"])

    if source.suffix.lower() == ".zip":
        key = player.import_archive(source, progress=progress, prepare=rebuild)
    else:
        key = rebuild(source)
    if before != vpmu.signature(old.rom) or vpmu.signature(source) != old.manifest["source"]:
        raise ValueError("Source or ROM changed during repair. Original pairing kept.")
    return switch(player, game, replace(game, native_pack=key))


def migrate(player, game, progress, *, destination=None):
    import native_session

    runtime = native_session.configured_runtime()
    if runtime and game.native_pack:
        return rebuild_companion(player, game, runtime, progress)
    if not runtime or game.imported_set or Path(game.image).suffix.lower() != ".raw":
        raise ValueError("Choose a legacy card with an installed UnSpike runtime.")
    home = player.import_home()
    if destination is not None and home != destination:
        raise ValueError("The VPX PinMAME folder changed. Review the destination and retry.")
    prepared = prepare(player, game, progress, home, runtime,
                       player.native_map_title(game.title) or game.title)
    return switch(player, game, prepared)


def prepare(player, game, progress, home, runtime, title, *, origin=None):
    """Build the ZIP and companion without modifying the library."""
    import native_card

    card = Path(game.image)
    source = vpmu.signature(card)
    origin = origin or card
    original = vpmu.signature(origin)
    rom = player.prepare_vpmu_rom(game, home, lambda text, _: progress(text), origin=origin)
    path = home / "roms" / (rom.name + ".zip")
    before = vpmu.signature(path)
    if rom.title != game.title or vpmu.inspect_set(path, rom.name) != rom:
        raise ValueError("The verified ROM does not match this game.")
    if game.vpmu_table:
        vpmu.table_set(Path(game.vpmu_table), game.title, rom.name)
    progress("Preparing local UnSpike libraries and save identity…")
    if game.table and Path(game.table).is_file():
        import play_spike2
        table = Path(game.table)
        title = play_spike2.read_title(table, play_spike2.embedded_script(table))
    cache = player.setup.data / "native/profiles" if origin == card else None
    profile = native_card.derive_profile(runtime, card, title, cache)
    if profile.game != game.title:
        raise ValueError("The native profile does not match this game.")
    check_save_path(player.setup.data, profile)
    key = create_pack(player.setup.data, runtime, card, path, profile, original)
    if source != vpmu.signature(card) or original != vpmu.signature(origin) or before != vpmu.signature(path):
        raise ValueError("Files changed during migration. Original pairing kept.")
    return replace(game, image=str(path), imported_set=rom.name,
                   source_card=str(origin), native_pack=key, image_version=rom.version)


def download_for(settings, game):
    for filename, record in settings.get("zip_imports", {}).items():
        if (isinstance(record, dict) and isinstance(record.get("game"), dict)
                and record["game"].get("image") == game.source_card
                and record["game"].get("title") == game.title and Path(filename).is_file()):
            return Path(filename)
    raise ValueError("The original ZIP download is unavailable. Keep the original card.")


def cleanup(player, game, progress):
    """Remove only an explicitly selected, byte-for-byte recoverable managed import."""
    from spike2_vpx.player import game_from_row

    data = player.setup.data
    card = Path(game.source_card)
    raw = replace(game, image=str(card), imported_set="", source_card="", native_pack="")
    if (not game.table or player.setup.settings.get("tested_rom_packs", {}).get(game.native_pack) != game.table):
        raise ValueError("Play the shared UnSpike table successfully before removing the managed copy.")
    if (not storage.plain_directory(card.parent)
            or not re.fullmatch(r"[\w.-]+-[a-f0-9]{32}\.raw", card.name)
            or player.managed_card(raw) != card or card.stat().st_nlink != 1):
        raise ValueError("Only an app-managed extracted card can be removed.")
    original = download_for(player.setup.settings, game)
    backup = vpmu.signature(original)
    shared = guest(data, game)
    source = vpmu.signature(card)
    rom = vpmu.signature(shared.rom)
    if source != shared.manifest["source"] or digest(shared.rom) != shared.manifest["rom"]:
        raise ValueError("The card or ROM has changed. Keep the original card.")
    progress("Comparing the managed card with its original ZIP download…")
    with ZipFile(original) as archive:
        candidates = [m for m in archive.infolist() if m.filename.lower().endswith(".raw")]
        if len(candidates) != 1 or candidates[0].file_size != source[1]:
            raise ValueError("The download no longer contains the original card.")
        with archive.open(candidates[0]) as member:
            if file_digest(member, "sha256").hexdigest() != digest(card):
                raise ValueError("The download and managed card differ. Nothing was removed.")

    def remove(settings):
        rows = [game_from_row(row) for row in settings.get("games", [])]
        if (game not in rows or not storage.plain_directory(card.parent)
                or storage.native_image_dir(data, settings).resolve() != card.parent.resolve()
                or player.managed_card(raw) != card or card.stat().st_nlink != 1
                or download_for(settings, game) != original or backup != vpmu.signature(original)
                or source != vpmu.signature(card) or rom != vpmu.signature(shared.rom)
                or digest(shared.pack) != shared.key or any(
                    row and row != game and any(p and Path(p).resolve() == card.resolve()
                                                for p in (row.image, row.source_card)) for row in rows)):
            raise ValueError("The library or files changed. Keep the original card.")
        card.unlink()
        return False

    player.setup.update_settings(remove)


def restore(player, game):
    card = Path(game.source_card)
    if not game.native_pack:
        raise ValueError("Choose a shared ROM.")
    if card.suffix.lower() == ".zip":
        if not card.is_file():
            raise ValueError("Locate the original ZIP download before restoring the card.")
        card = Path(player.import_archive(card, game).image)
    elif not card.is_file():
        download = download_for(player.setup.settings, game)
        card = Path(player.import_archive(download, game).image)
    player.inspect_image(card, game)
    return switch(player, game, replace(game, image=str(card), imported_set="", source_card="", native_pack=""))
