"""Share an unmodified VPMU set with UnSpike using local card-derived metadata."""

from dataclasses import asdict, dataclass, replace
from hashlib import file_digest
import json
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from spike2_vpx import storage, vpmu

# Dependencies of the native guest that the VPMU builder can omit.
LIBRARIES = (
    "libasound.so.2", "libgobject-2.0.so.0", "libglib-2.0.so.0",
    "libgstreamer-0.10.so.0", "libgstapp-0.10.so.0", "libgstvideo-0.10.so.0",
    "libffi.so.6", "libgthread-2.0.so.0", "libgmodule-2.0.so.0",
    "libxml2.so.2", "libgstbase-0.10.so.0",
)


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
        # Refuse names the engine's simple USTAR reader cannot represent before switching.
        tarfile.TarInfo(name).tobuf(format=tarfile.USTAR_FORMAT)
        yield name, item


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
                            rom=digest(rom), source=source)
            pack.writestr("profile.json", json.dumps(manifest))
            for lib in LIBRARIES:
                if any(folder + lib in names for folder in ("lib/", "usr/lib/")):
                    continue
                for folder in ("usr/lib/", "lib/"):
                    name = folder + lib
                    target = reader.resolve(profile.root_part, "/" + name, "")
                    content = reader._inspect(profile.root_part, "read", target)
                    if content:
                        pack.writestr(name, content)
                        break
                else:
                    raise ValueError(f"Missing {lib}. Keep this game on the original card.")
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
        """Produce a temporary read-only lower filesystem, never extract host paths."""
        before = vpmu.signature(self.rom), vpmu.signature(self.pack)
        if digest(self.pack) != self.key or digest(self.rom) != self.manifest["rom"]:
            raise ValueError("Shared ROM or companion changed. Restore the card and migrate again.")
        target = directory / "guest.tar"
        with ZipFile(self.rom) as archive, ZipFile(self.pack) as pack:
            files = list(members(archive, self.profile.game))
            extras = [(item.filename, item) for item in pack.infolist() if item.filename != "profile.json"]
            allowed = {folder + lib for folder in ("lib/", "usr/lib/") for lib in LIBRARIES}
            if any(name not in allowed for name, _ in extras):
                raise ValueError("Unexpected UnSpike companion library.")
            vpmu.require_space(directory, sum(i.file_size + 1024 for _, i in files + extras) + 10240)
            with tarfile.open(target, "x", format=tarfile.USTAR_FORMAT) as tar:
                for container, entries in ((archive, files), (pack, extras)):
                    for name, item in entries:
                        if cancelled():
                            raise RuntimeError("Shared ROM launch cancelled.")
                        info = tarfile.TarInfo(name)
                        info.mode, info.size = 0o755, item.file_size
                        with container.open(item) as stream:
                            tar.addfile(info, stream)
        if before != (vpmu.signature(self.rom), vpmu.signature(self.pack)):
            raise ValueError("The shared files changed while staging. Retry the launch.")
        return target


def check_save_path(data, profile):
    # The Windows engine creates a temporary NVRAM file before publishing a save.
    upper = data.resolve() / "native/saves" / profile.game / profile.elf_sha256
    temporary = upper / "data" / f"nvram-{profile.game}.bin.tmp"
    if len(str(temporary).encode("utf-16-le")) // 2 >= 260:
        raise ValueError("UnSpike cannot write NVRAM at this path. Use a shorter application data path.")


def guest(data, game):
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
    check_save_path(data, profile)
    return Guest(profile, path, Path(game.image), manifest, game.native_pack)


def switch(player, old, new):
    from spike2_vpx.player import game_from_row

    def change(settings):
        rows = settings.get("games", [])
        matches = [r for r in rows if game_from_row(r) == old]
        if len(matches) != 1 or any(Path(r["image"]) == Path(new.image) for r in rows if game_from_row(r)):
            raise ValueError("Library changed or destination already paired. Review Games.")
        changes = {k: getattr(new, k) for k in ("image", "imported_set", "source_card", "native_pack")}
        matches[0].update(changes, image_version=new.image_version)
        for row in settings.get("pairing_history", []):
            if (prior := game_from_row(row)) and prior.title == old.title and prior.image == old.image:
                row.update(changes)
        return True

    player.setup.update_settings(change)
    return new


def automatic(player, game, progress):
    """Run only after the ordinary card pairing has been saved successfully."""
    if game.imported_set or player.setup.settings.get("share_new_cards") is not True:
        return game, ""
    try:
        migrated = migrate(player, game, progress)
    except (OSError, ValueError, RuntimeError, BadZipFile) as error:
        return game, f"Kept the raw card. ROM sharing failed. {error}"
    return migrated, f"Shared ROM {migrated.imported_set} ready."


def migrate(player, game, progress):
    import native_card
    import native_session

    runtime = native_session.configured_runtime()
    if not runtime or game.imported_set or Path(game.image).suffix.lower() != ".raw":
        raise ValueError("Choose a legacy card with an installed UnSpike runtime.")
    card = Path(game.image)
    source = vpmu.signature(card)
    home = player.setup.data / "vpmu/pinmame"
    rom = player.prepare_vpmu_rom(game, home, lambda text, _: progress(text))
    path = home / "roms" / (rom.name + ".zip")
    before = vpmu.signature(path)
    if rom.title != game.title or vpmu.inspect_set(path, rom.name) != rom:
        raise ValueError("The verified ROM does not match this game.")
    if game.vpmu_table:
        vpmu.table_set(Path(game.vpmu_table), game.title, rom.name)
    progress("Preparing local UnSpike libraries and save identity…")
    title = game.title
    if game.table and Path(game.table).is_file():
        import play_spike2
        table = Path(game.table)
        title = play_spike2.read_title(table, play_spike2.embedded_script(table))
    profile = native_card.derive_profile(runtime, card, title, player.setup.data / "native/profiles")
    if profile.game != game.title:
        raise ValueError("The native profile does not match this game.")
    check_save_path(player.setup.data, profile)
    key = create_pack(player.setup.data, runtime, card, path, profile, source)
    if source != vpmu.signature(card) or before != vpmu.signature(path):
        raise ValueError("Files changed during migration. Original pairing kept.")
    return switch(player, game, replace(game, image=str(path), imported_set=rom.name,
                  source_card=game.image, native_pack=key, image_version=rom.version))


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
    if not card.is_file():
        download = download_for(player.setup.settings, game)
        card = Path(player.import_archive(download, game).image)
    player.inspect_image(card, game)
    return switch(player, game, replace(game, image=str(card), imported_set="", source_card="", native_pack=""))
