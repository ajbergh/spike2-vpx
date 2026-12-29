"""VPX-only VPMU support. Keep all game software local and never replace a user's set."""

from dataclasses import dataclass
from functools import lru_cache
import hashlib
from pathlib import Path
import os
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile, ZIP_STORED

from spike2_vpx import platforms, standalone, versions, vpx

BUILDER = Path(__file__).resolve().parents[1] / "vpmu-rombuilder.exe"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class RomSet:
    name: str
    title: str
    version: str
    files: dict
    alias_of: str = ""


@lru_cache(maxsize=1)
def _catalog(builder, modified):
    result = subprocess.run([builder, "--catalog"], capture_output=True, encoding="utf-8",
                            creationflags=HIDDEN, timeout=30)
    if result.returncode:
        raise ValueError(f"Cannot read the VPMU catalog. {result.stderr}")
    sets = {}
    for line in result.stdout.splitlines():
        kind, name, first, second = line.split("\t")
        if kind == "set" and re.fullmatch(r"[a-z0-9_]+", name):
            version = second.split()
            if not version:
                raise ValueError("Unexpected VPMU catalog format.")
            current = sets[name] = RomSet(name, first, version[-1], {})
        elif kind == "rom" and sets:
            current.files[name] = (int(first), int(second))
        else:
            raise ValueError("Unexpected VPMU catalog format.")
    if not sets or any("game" not in s.files for s in sets.values()):
        raise ValueError("Incomplete VPMU catalog.")
    return sets


def catalog():
    bundled = {}
    if BUILDER.is_file():
        bundled = _catalog(BUILDER, BUILDER.stat().st_mtime_ns)
    extra = platforms.library_roms()
    if not BUILDER.is_file() and not extra:
        raise ValueError("Missing vpmu-rombuilder.exe. Build the VPMU helper as described in Docs/Development.md.")
    merged = dict(bundled)
    for key, row in extra.items():
        if key in merged or not isinstance(row, dict):
            continue
        merged[key] = RomSet(str(row.get("name", key)), str(row.get("title", key)),
                             str(row.get("version", "")),
                             {name: tuple(spec) for name, spec in (row.get("files") or {}).items()})
    for key, row in platforms.data()[1].get("sets", {}).items():
        if not row.get("alias_of") or key in merged:
            continue
        base = merged.get(row["alias_of"])
        if base:
            merged[key] = RomSet(key, base.title, base.version, dict(base.files), alias_of=base.name)
    return merged


def machine_rom(key):
    row = platforms.machine(key)
    if not row or (not row.get("files") and row.get("platform") != "spike3" and not row.get("dynamic")):
        raise ValueError(f"No ROM inventory for {key}.")
    version = row.get("version", "")
    return RomSet(key, key, version, {name: tuple(spec) for name, spec in row["files"].items()})


def _sha256_member(archive, member):
    digest = hashlib.sha256()
    with archive.open(member) as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _spike3_name(raw, directory):
    """Validate a Spike 3 ZIP member like vpmu's spike3_set.cpp valid_entry_name/guest_path."""
    name = raw
    while name.startswith("./"):
        name = name[2:]
    if directory and name.endswith("/"):
        name = name[:-1]
    if (not name or len(name) > 0xFFFF or name.startswith("/") or "\\" in name or ":" in name
            or any(part in ("", ".", "..") for part in name.split("/"))):
        raise ValueError(f"SPIKE 3 ROM set has an unsafe entry name: {raw!r}.")
    return name


def _spike3_key(archive, infos, path, expected, check_data):
    """Identify a self-contained SPIKE 3 root ZIP by its games/<folder>/game executable."""
    entries = platforms.spike3_sets()
    wanted = platforms.machine(expected) if expected else {}
    expected_row = wanted if wanted.get("platform") == "spike3" else {}
    named = (expected or path.stem).casefold()

    def strip(name):
        while name.startswith("./"):
            name = name[2:]
        return name

    looks = bool(expected_row) or named in entries or any(
        strip(info.filename).startswith("games/") for info in infos)
    if not looks:
        return ""
    members = {}
    for info in infos:
        directory = info.is_dir() or info.filename.endswith("/")
        name = _spike3_name(info.filename, directory)
        if directory:
            continue
        if name in members:
            raise ValueError("Duplicate filenames in VPMU set.")
        members[name] = info
    games = [name for name in members if re.fullmatch(r"games/[a-z0-9_]+/game", name)]
    if len(games) != 1:
        raise ValueError("A SPIKE 3 set needs one game filesystem under games/<title>/game.")
    executable = games[0]
    if not any(name in members for name in ("lib/ld-linux-aarch64.so.1", "lib64/ld-linux-aarch64.so.1")):
        raise ValueError("Incomplete SPIKE 3 ROM set. Include its full filesystem with lib/ld-linux-aarch64.so.1.")
    def executable_path(row):
        return (row.get("executable") or {}).get("path", "")

    candidates = {key: row for key, row in entries.items()
                  if not executable_path(row) or executable_path(row) == executable}
    if expected_row:
        if expected not in entries:
            raise ValueError(f"This table requires {expected}, but this is a SPIKE 3 set for {executable}.")
        if expected not in candidates:
            raise ValueError(f"This table requires {expected}, but this is a SPIKE 3 set for {executable}.")
        candidates = {expected: entries[expected]}
    if not candidates:
        raise ValueError("Unknown SPIKE 3 ROM set. Check the VPMU Spike 3 version and game folder.")
    if not check_data:
        if named in candidates:
            return named
        if len(candidates) == 1:
            return next(iter(candidates))
        raise ValueError("Name this SPIKE 3 ROM set <set>.zip or verify its game executable.")
    digest = _sha256_member(archive, members[executable])
    matches = [key for key, row in candidates.items()
               if (row.get("executable") or {}).get("sha256") == digest]
    if len(matches) == 1:
        return matches[0]
    unverified = {key for key, row in candidates.items()
                  if not (row.get("executable") or {}).get("sha256")}
    if named in unverified:
        return named
    raise ValueError(f"Unknown SPIKE 3 executable version (game SHA-256 {digest}).")


def inspect_set(path, expected=None, *, allow_card=False, builder_only=False, check_data=True):
    """Identify by the ROMs themselves, including renamed ZIPs. Never extract members.

    check_data=False reads only the ZIP directory, for listing sets without reading their data.
    """
    path = Path(path)
    try:
        with ZipFile(path) as archive:
            infos = archive.infolist()
            entries = [i for i in infos if not i.is_dir()]
            if allow_card and any(i.filename.lower().endswith(".raw") for i in entries):
                return None
            files = {i.filename: (i.file_size, i.CRC) for i in entries}
            key = platforms.identify_zip(files)
            if not key:
                key = _spike3_key(archive, infos, path, expected, check_data)
            if not key:
                named = path.stem.casefold()
                row = platforms.machine(named)
                if (row.get("dynamic") and not row.get("files") and row.get("platform") != "spike3"
                        and platforms.external(named)):
                    key = named
            if key:
                if not platforms.external(key) and not builder_only:
                    raise ValueError("SPIKE 1 supports ROM building only. Playback requires a supported plugin.")
                if any(not files.get(name, (0,))[0] for name in platforms.machine(key).get("required", ())):
                    raise ValueError(f"Incomplete {key} set. Rebuild it with the kit card and packages.")
            elif "game" not in files or "image.bin" not in files:
                if allow_card:
                    return None
                raise ValueError("Missing or unknown VPMU ROM files.")
            # Linux guests distinguish case; only SPIKE 2 and the older set kinds fold it.
            spike3 = bool(key and platforms.machine(key).get("platform") == "spike3")
            if not spike3 and (len(files) != len(entries)
                               or len({name.casefold() for name in files}) != len(entries)):
                raise ValueError("Duplicate filenames in VPMU set.")
            if any(i.compress_type != ZIP_STORED or i.flag_bits & 1 for i in entries):
                raise ValueError("VPMU needs a stored, unencrypted ROM set.")
            if key:
                matches = [machine_rom(key)]
            else:
                if not files["image.bin"][0] or not files.get("boot/zImage", (0,))[0]:
                    raise ValueError("Incomplete VPMU set. Rebuild it from the original card.")
                matches = [s for s in catalog().values()
                           if not s.alias_of and all(files.get(k) == v for k, v in s.files.items())]
            if len(matches) != 1:
                raise ValueError("Unknown or incomplete SPIKE 2 ROM set. Check the VPMU version and CRCs.")
            if expected and matches[0].name != expected:
                raise ValueError(f"This table requires {expected}, but the image contains {matches[0].name}.")
            if check_data and (bad := archive.testzip()):
                raise ValueError(f"VPMU CRC check failed for {bad}.")
            return matches[0]
    except BadZipFile as exc:
        raise ValueError(f"Unable to extract this ZIP. {exc}") from exc


def pad_vpmu_set(script):
    # PAD conversions keep cGameName for table-local features such as PuP.
    # The wrapper assigns the actual ROM set to its VPMU controller.
    names = re.findall(r'(?im)^[ \t]*(?:(?:public|private)[ \t]+)?const[ \t]+padvpmuset[ \t]*=[ \t]*"(\w+)"'
                       r"[ \t]*(?:'[^\r\n]*)?\r?$", script)
    if len(names) != 1:
        return ""
    required = (
        r"set\s+controller\s*=\s*padvpmucontroller\s*\(\s*\)",
        r'set\s+\w+\s*=\s*createobject\s*\(\s*"VPMU\.Controller"\s*\)',
        r"(?:\w+)?\.gamename\s*=\s*padvpmuset",
    )
    if all(re.search(r"(?im)^[ \t]*" + pattern + r"[ \t]*(?:'[^\r\n]*)?\r?$", script)
           for pattern in required):
        return names[0].lower()
    return ""


def script_set(script):
    if name := pad_vpmu_set(script):
        return name
    # Some table authors create VPMU.Controller directly and assign its
    # GameName instead of using PAD's wrapper or spike2.vbs.
    if name := platforms.controller_set(script):
        return name
    names = re.findall(r'(?im)^[ \t]*(?:(?:public|private)\s+)?const\s+cgamename\s*=\s*"(\w+)"', script)
    if len(names) != 1 or not re.search(r'(?im)^[ \t]*LoadVPM(?:ALT)?\s+[^\'\r\n]*"spike2\.vbs"', script):
        return ""
    return names[0].lower()


def requested_set(script):
    """The set a script names, whether or not VPMU has that version."""
    if name := script_set(script) or platforms.controller_set(script):
        return name
    names = re.findall(r'(?im)^[ \t]*(?:(?:public|private)\s+)?const\s+cgamename\s*=\s*"(\w+)"', script)
    return names[0].lower() if len(names) == 1 else ""


def table_set(table, title, imported=""):
    versions.check_current(table)
    sidecar = table.with_suffix(".vbs")
    script = (sidecar.read_text(encoding="utf-8-sig", errors="replace") if sidecar.is_file()
              else vpx.embedded_script(table))
    return check_script(script, title, imported)


def pairing_set(table, title, imported=""):
    """The set the table would run for this game, and whether an override has to be set
    aside first. Changes no files, so a refused or cancelled choice leaves them alone."""
    try:
        return table_set(table, title, imported), False
    except ValueError:
        if not versions.pending(table, imported):
            raise
    return check_script(versions.script_without_override(table), title, imported), True


def check_script(script, title, imported=""):
    """The set that a table script runs, if it is the game being paired."""
    creates = re.search(r'(?im)^[^\'\r\n]*\bCreateObject\s*\(\s*"VPMU\.Controller"\s*\)', script)
    if platforms.external(imported):
        name = platforms.identify_script(script)
        if name != imported or title != imported:
            other = name or requested_set(script)
            if title == imported and creates and versions.same_game(other, imported):
                raise versions.VersionMismatch(other, imported)
            raise ValueError(f"Choose a VPMU table for {imported}. Detected {name or 'no supported set'}.")
        loader = platforms.loader(name)
        # A table that names its game on VPMU's controller needs no loader line.
        if platforms.controller_set(script) != name and not re.search(
                r'(?im)^[ \t]*LoadVPM(?:ALT)?\s+[^\'\r\n]*"' + re.escape(loader) + '"', script):
            raise ValueError(f"{name} needs {loader}.")
        if not creates:
            raise ValueError(f"Choose a VPMU-ready table for {name}. Its script must create VPMU.Controller.")
        return machine_rom(name)
    name = script_set(script)
    if not name:
        raise ValueError("Choose a VPMU table using spike2.vbs and cGameName, a PAD-VPMU "
                         "conversion, or a direct VPMU.Controller GameName assignment. "
                         "Check for a .vbs override beside the table.")
    rom = catalog().get(name)
    if rom and rom.alias_of and imported and rom.alias_of == imported:
        return catalog()[imported]
    if not rom or rom.title != title or (imported and rom.name != imported):
        ours = catalog().get(imported)
        if ours and ours.title == title and versions.same_game(name, imported):
            raise versions.VersionMismatch(name, imported)
        raise ValueError(f"This table requests {name}. Choose a VPMU table for {imported or title}.")
    return rom


def installation(exe, arguments, *, data=None):
    """Check the common profile before resolving any machine-specific script."""
    if not exe or not vpx.native_player_supported(exe):
        raise ValueError("VPMU requires Windows x64 VPX 10.9 BGFX build 7092 or later. Select it in Setup.")
    plugin, prefs, _ = standalone.vpmu_paths(exe, arguments)
    required = [plugin / name for name in ("plugin.cfg", "plugin-vpmu64.dll", "vpmu64.dll",
                                            "libEGL.dll", "libGLESv2.dll")]
    for path in required:
        if not path.is_file():
            raise ValueError(f"Install VPMU for this VPX player. Missing {path}.")
    entry = standalone.read_plugin(plugin / "plugin.cfg")
    if not entry or entry.id.casefold() != "vpmu" or not entry.available:
        raise ValueError(f"Invalid Windows x64 VPMU plugin configuration in {plugin}. Check Setup > VPX & plugins.")
    ini = vpx.effective_ini(exe, arguments)
    # Setup, table review and direct launches can repair only the app-owned
    # profile. Standalone package verification remains strictly read-only.
    if data is not None:
        private = standalone.profile(data, exe)
        if private.is_file():
            ini = private

    def enabled(path):
        return vpx.vpx_ini_get(("Enable",), section="Plugin.VPMU", path=path)["Enable"] == "1"

    if not enabled(ini):
        if data is None:
            raise ValueError(f"Enable VPMU in Setup > VPX & plugins before playing ({ini}).")
        ini = standalone.save_profile(data, exe, ini, {"Plugin.VPMU": {"Enable": 1}})
        if not enabled(ini):
            raise ValueError(f"Could not enable VPMU in the private launch profile ({ini}).")
    return ini, prefs


def runtime(exe, arguments, key="", table=None, *, data=None):
    ini, prefs = installation(exe, arguments, data=data)
    if loader := platforms.loader(key):
        script = standalone.system_script(exe, prefs, loader, table)
        if not script.is_file():
            raise ValueError(f"Install VPMU for this VPX player. Missing {script}.")
    return ini


def launch_args(exe, args, ini, temporary, home, vr):
    # Avoid changing other tables' ROM lookup or disabling the user's VPX DOF plugin.
    target = temporary / "VPinballX.ini"
    shutil.copyfile(ini, target)
    vpx.vpx_ini_set({"PinMAMEPath": str(home)}, section="Plugin.VPMU", path=target)
    vpx.vpx_ini_set({"Enable": 0}, section="Plugin.Spike2LCD", path=target)
    vpx.vpx_ini_set({"Enable": 0}, section="Plugin.Spike2Lights", path=target)  # enabled with its zones
    vpx.vpx_ini_set({"AskToTurnOn": 0 if vr else 2}, section="PlayerVR", path=target)
    return [str(exe), *vpx.strip_ini_args(args), "-Ini", str(target)]


def build(image, work, progress):
    output = work / "output"
    output.mkdir()
    if not image.name.lower().endswith((".sdcard.raw", ".sdcard.raw.zip")):
        # Upstream selects the machine family by suffix. Alias instead of renaming the card.
        alias = work / "card.sdcard.raw"
        try:
            alias.hardlink_to(image)
        except OSError:
            progress("Copying card for VPMU", False)
            require_space(work, image.stat().st_size)
            shutil.copyfile(image, alias)
        image = alias
    return run_builder([image], output, progress)


def require_space(folder, size):
    if shutil.disk_usage(folder).free < size:
        raise ValueError(f"Free up space on {folder.anchor} before copying {size:,} bytes.")


def run_builder(inputs, output, progress):
    with subprocess.Popen([BUILDER, *inputs, output], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace", creationflags=HIDDEN) as process:
        last = ""
        for line in process.stdout:
            last = line.strip()
            progress(last, False)
        if process.wait():
            raise ValueError(f"VPMU could not build this card. {last}")
    files = list(output.glob("*.zip"))
    if len(files) != 1:
        raise ValueError("VPMU did not produce a single ROM set.")
    return files[0]


def build_machine(inputs, destination, expected, progress):
    """Stage a selected machine with upstream rombuild, then verify before publishing."""
    if platforms.built_in_vpmu(expected):
        raise ValueError("Make this set with Add a game in VPMU, then import its ZIP here.")
    if not inputs or not (platforms.external(expected) or platforms.machine(expected).get("platform") == "spike1"):
        raise ValueError("Select a supported machine and its original files.")
    if destination.exists() or destination.suffix.lower() != ".zip":
        raise ValueError("Choose a new .zip filename. Existing sets are preserved.")
    before = [signature(Path(path)) for path in inputs]
    with TemporaryDirectory(dir=destination.parent, prefix=".vpmu-") as folder:
        staged = run_builder(["--machine", *inputs], Path(folder), lambda line, _: progress(line))
        inspect_set(staged, expected, builder_only=True)
        if before != [signature(Path(path)) for path in inputs]:
            raise ValueError("A source changed while building. Check the files again.")
        publish(staged, destination)
    return destination


def signature(path):
    info = path.stat()
    return [str(path.resolve()), info.st_size, info.st_mtime_ns, info.st_ino]


def cache_builder():
    """The builder signature plus the installed VPMU catalog source when dynamic sets are active."""
    builder = signature(BUILDER) if BUILDER.is_file() else None
    source = platforms.library_source()
    if source and platforms.library_roms():
        return [builder, source]
    return builder


def prepare(image, home, rom, imported, progress, cache, *, title=None, origin=None):
    """Publish only after the builder output matches this table's exact set."""
    # Temporary raw paths change on each import. Cache against the original download.
    staged_image = signature(image)
    source = signature(origin) if origin else staged_image
    builder = cache_builder()
    # Without a native card probe the builder identifies both title and revision.
    candidates = [rom] if rom else [s for s in catalog().values() if title is None or s.title == title]
    if not candidates:
        raise ValueError(f"No VPMU set for {title}.")
    for item in candidates:
        target = home / "roms" / (item.name + ".zip")
        if target.is_file():
            record = cache.get(str(target))
            target_signature = signature(target)
            if (isinstance(record, list) and len(record) == 3 and record[2] == builder
                    and record[1] == target_signature
                    and (record[0] == source or target.samefile(image))):
                return item

    progress("Checking VPMU ROMs", False)
    home.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=home, prefix=".vpmu-") as folder:
        work = Path(folder)
        if not imported:
            # On first patch the raw card itself identifies the exact catalog revision.
            progress("Building VPMU ROMs", False)
            staged = build(image, work, progress)
            found = inspect_set(staged, rom.name if rom else None)
            if found not in candidates:
                raise ValueError("The card does not match the selected game.")
            rom = found
        target = home / "roms" / (rom.name + ".zip")
        existing = target.is_file()
        if existing:
            previous = signature(target)
            inspect_set(target, rom.name)
            if imported and not target.samefile(image):
                inspect_set(image, rom.name)
        elif imported:
            staged = work / target.name
            require_space(work, image.stat().st_size)
            shutil.copyfile(image, staged)
            inspect_set(staged, rom.name)
        if staged_image != signature(image) or (origin and source != signature(origin)):
            raise ValueError("The source image changed during preparation. Try again.")
        if not existing:
            publish(staged, target)
        actual = signature(target)
        if existing and actual != previous:
            raise ValueError("The existing ROM set changed during preparation. Try again.")
        previous_record = cache.get(str(target))
        # A direct download creates a pairing pointing at the published ZIP.
        # Playing that ZIP must not displace the original download's cache key.
        if not (imported and source == actual and isinstance(previous_record, list)
                and len(previous_record) == 3 and previous_record[1:] == [actual, builder]):
            cache[str(target)] = [source, actual, builder]
        return rom


def link_local_set(image, directory, rom):
    """VPX gives table-local ROM directories precedence over PinMAMEPath."""
    target = directory / (rom.name + ".zip")
    if target.is_file():
        return  # Verified by prepare(), never replace a user's existing set.
    inspect_set(image, rom.name)
    try:
        target.hardlink_to(image)
    except FileExistsError:
        if not target.is_file():
            raise
    except OSError as error:
        raise ValueError(f"VPX uses {directory} first. Could not link the verified ROM there. "
                         "Use a table folder without a local pinmame/roms directory or put the "
                         "table on the same drive as the ROM.") from error


def publish(staged, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        staged.rename(target)  # Windows refuses to replace a concurrent import.
    else:
        target.hardlink_to(staged)
