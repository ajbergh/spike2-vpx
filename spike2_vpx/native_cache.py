"""Migrate the SD-card RAW cache and retire the old table controller during Windows Setup."""

from contextlib import suppress
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from spike2_vpx.storage import (
    NATIVE_CACHE_SETTING, cached_raw_files, native_image_dir, plain_directory, set_sparse,
)


CHUNK = 1024 * 1024


def same_bytes(first, second):
    """Compare complete contents in large blocks. filecmp reads 8 KiB at a time."""
    with first.open("rb") as one, second.open("rb") as two:
        if os.fstat(one.fileno()).st_size != os.fstat(two.fileno()).st_size:
            return False
        while block := one.read(CHUNK):
            if two.read(len(block)) != block:
                return False
        return not two.read(1)


def stage_raw(source, staged):
    # Keep the original path usable until commit without duplicating data on NTFS.
    try:
        os.link(source, staged)
        return
    except OSError:
        pass

    from spike2_vpx.player import Player

    with source.open("rb") as original, staged.open("xb") as copy:
        if os.name == "nt":
            # Filesystems without sparse files still receive a complete image.
            with suppress(OSError):
                set_sparse(copy)
        Player.copy_card(original, copy, os.fstat(original.fileno()).st_size, "", None)
        copy.flush()
        os.fsync(copy.fileno())
    # The original is deleted after the commit. Never trust a copy that was not read back.
    if not same_bytes(source, staged):
        raise OSError(f"The copy of {source.name} differs from the original. Nothing was removed.")


def update_image_paths(settings, moved):
    games = settings.get("games")
    imports = settings.get("zip_imports")
    rows = list(games) if isinstance(games, list) else []
    if isinstance(settings.get("pairing_history"), list):
        rows.extend(settings["pairing_history"])
    if isinstance(imports, dict):
        rows.extend(entry.get("game") for entry in imports.values() if isinstance(entry, dict))
    for row in rows:
        for field in ("image", "source_card"):
            if isinstance(row, dict) and isinstance(row.get(field), str) and row[field]:
                destination = moved.get(Path(row[field]))
                if destination is not None:
                    row[field] = str(destination)


def migrate(setup, selection):
    """Commit the cache setting and rewritten paths together before retiring source files."""
    default = setup.data / "images"
    parent = Path(selection) if selection else default
    if not parent.is_absolute() or (os.name == "nt" and len(parent.drive) != 2):
        raise ValueError("Choose an SD-card cache folder on a Windows drive.")
    parent = Path(os.path.abspath(parent))

    setup.data.mkdir(parents=True, exist_ok=True)
    with setup._settings_lock():
        try:
            settings = json.loads(setup.settings_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            settings = {}
        if not isinstance(settings, dict):
            raise ValueError(f"The SPIKE 2 VPX settings file is invalid: {setup.settings_path}")
        source = native_image_dir(setup.data, settings)
        if parent == default:
            settings.pop(NATIVE_CACHE_SETTING, None)
        else:
            settings[NATIVE_CACHE_SETTING] = str(parent)
        destination = native_image_dir(setup.data, settings)
        if destination == source:
            if destination != default:
                plain_directory(destination)
                destination.mkdir(parents=True, exist_ok=True)
            return []
        if (source in destination.parents or destination in source.parents
                or default in destination.parents):
            raise ValueError("Choose a cache location outside the current cache and default images folders.")
        if not Path(source.anchor).is_dir():
            raise OSError(f"Reconnect the drive with the existing SD-card cache: {source}")
        files = cached_raw_files(source) if plain_directory(source) else []
        plain_directory(destination)
        destination.mkdir(parents=True, exist_ok=True)

        moved = {}
        created = []
        try:
            with TemporaryDirectory(dir=destination) as staging:
                for image in files:
                    target = destination / image.name
                    if target.exists() or target.is_symlink():
                        if not target.is_symlink() and target.is_file() and same_bytes(image, target):
                            moved[image] = target
                            continue
                        target = destination / (uuid4().hex + ".raw")
                    staged = Path(staging) / target.name
                    stage_raw(image, staged)
                    staged.rename(target)
                    created.append(target)
                    moved[image] = target
                update_image_paths(settings, moved)
            setup._write_settings(settings)
        except Exception:
            for image in created:
                with suppress(OSError):
                    image.unlink()
            raise
        setup.settings = settings

        leftovers = []
        for image in moved:
            try:
                image.unlink()
            except OSError:
                leftovers.append(image)
        with suppress(OSError):
            source.rmdir()
        return leftovers


def main(selection_file, report_file):
    import msvcrt
    from spike2_vpx_setup import APP, Setup
    from spike2_vpx import legacy_controller

    report = Path(report_file)
    try:
        selection, _, previous_app = Path(selection_file).read_text(encoding="utf-8-sig").partition("\n")
        previous_app = previous_app.rstrip("\r\n")
        setup = Setup(log_to_file=False)
        setup.data.mkdir(parents=True, exist_ok=True)
        with setup.window_lock_path.open("a+b") as lock:
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Close SPIKE 2 VPX and run Setup again.") from exc
            # Earlier releases registered a controller from files this release removes.
            for app in (APP, previous_app):
                if app:
                    legacy_controller.unregister(app)
            leftovers = migrate(setup, selection)
        if leftovers:
            report.write_text(f"Cache migration completed. Some original copies could not be removed "
                              f"from {leftovers[0].parent}.", encoding="utf-8-sig")
    except Exception as exc:
        report.write_text(f"Could not configure the SD-card cache. {exc}", encoding="utf-8-sig")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
