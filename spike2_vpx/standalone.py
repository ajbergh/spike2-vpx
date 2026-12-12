"""VPX Standalone ZIP distributions, plugin discovery and app-owned player profiles."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import tomllib
from urllib.request import Request
from zipfile import ZipFile

from spike2_vpx import net, payloads, support, window_layout

APP = Path(__file__).resolve().parents[1]
REPOS = {"VPX": "vpinball/vpinball", "VPMU": "VPMUnleashed/vpmu"}
VPX = payloads.Payload("VPX", "VPinballX-10.9.0-7328-01908a0fb-windows-x64-Release.zip",
                       "v10.9.0-7328-01908a0fb", "bd078e4e521caf45343747c940f2b003a9378ebe70f330904987cadacdfc1430",
                       123671367, "10.9.0.7328", "VPX Standalone")
VPMU = payloads.Payload("VPMU", "VPMU-v1.2.7-windows-x64.zip", "v1.2.7",
                        "3d4e24dc8e10c252b9febc966d40de44d0b4c971255f99c2d0b1c30892044ea5",
                        7158658, "1.2.7", "VPMU")
EXE = "VPinballX_BGFX64.exe"
MARKER = "spike2-standalone.json"
MODES = ("Disabled", "Floating", "Embedded in playfield")


@dataclass(frozen=True)
class Plugin:
    id: str
    version: str
    path: Path
    available: bool


def preferences(exe, args=()):
    import padvpx
    import play_spike2
    return play_spike2._cli_pref_path(exe, args) or Path(padvpx.vpx_ini_path()).parent / "10.9"


def plugins(exe, args=()):
    """An executable-local plugin takes precedence over the roaming copy."""
    result = {}
    for folder in (exe.parent, preferences(exe, args)):
        for cfg in sorted((folder / "plugins").glob("*/plugin.cfg")):
            try:
                doc = tomllib.loads(cfg.read_text(encoding="utf-8-sig"))
                info = doc["configuration"]
                name = info["id"]
                if not re.fullmatch(r"[\w.-]+", name):
                    continue
                libs = doc.get("libraries", {})
                dll = libs.get("windows.x64") or libs.get("windows", {}).get("x64")
                entry = Plugin(name, str(info.get("version", "?")), cfg.parent,
                               bool(dll and (cfg.parent / dll).is_file()))
                result.setdefault(name.casefold(), entry)
            except (ValueError, TypeError, KeyError, OSError, AttributeError):
                continue
    return result


def profile(data, exe):
    token = hashlib.sha256(str(exe.resolve()).casefold().encode()).hexdigest()[:20]
    return data / "standalone/profiles" / (token + ".ini")


def source_ini(data, exe, args=""):
    import play_spike2
    private = profile(data, exe)
    if private.is_file():
        return private
    if (exe.parent / MARKER).is_file():
        return exe.parent / "VPinballX.ini"
    return play_spike2._effective_bgfx_ini(exe, args)


def arguments(data, exe, custom):
    import play_spike2
    private = profile(data, exe)
    managed = (exe.parent / MARKER).is_file()
    if not managed and not private.is_file():
        return custom
    args = play_spike2._strip_ini_args(play_spike2.split_vpx_arguments(custom))
    if managed and not play_spike2._cli_pref_path(exe, args):
        prefs = data / "standalone/preferences"
        prefs.mkdir(parents=True, exist_ok=True)
        args.extend(["-PrefPath", str(prefs)])
    args.extend(["-Ini", str(source_ini(data, exe, custom))])
    return subprocess.list2cmdline(args)


def save_profile(data, exe, source, changes):
    """Apply just the edited fields to a private copy, preserving other sections."""
    import padvpx
    target = profile(data, exe)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        copy = Path(tmp) / "profile.ini"
        if source.is_file():
            shutil.copyfile(source, copy)
        else:
            copy.touch()
        for section, values in changes.items():
            padvpx.vpx_ini_set(values, section=section, path=copy)
        support.atomic_write(target, copy.read_bytes())
    return target


def layout(table, folder=""):
    if table:
        path = Path(table)
        for candidate in (path.with_suffix(".nix"), path.parent / (path.parent.name + ".nix")):
            if candidate.is_file():
                return str(candidate)
    return folder or "Bundled Nixie layouts"


def releases(key, docs):
    pattern = (r"VPinballX_BGFX-(10\.9\.\d+)-(\d+)-[a-f0-9]+-windows-standalone-x64-Release\.zip"
               if key == "VPX" else r"VPMU-v(\d+\.\d+\.\d+)-windows-x64\.zip")
    options = []
    for doc in docs:
        tag = doc.get("tag_name", "")
        if doc.get("draft") or not re.fullmatch(r"v[\w.-]+", tag):
            continue
        for item in doc.get("assets", []):
            name = item["name"]
            match = re.fullmatch(pattern, name)
            if key == "VPX" and not match:
                # Beta 2 dropped both BGFX and standalone from the preferred build name.
                match = re.fullmatch(r"VPinballX-(10\.9\.\d+)-(\d+)-[a-f0-9]+-windows-x64-Release\.zip", name)
                if match and int(match[2]) < 7328:
                    continue
            digest = item.get("digest") or ""
            if (not match or not re.fullmatch("sha256:[0-9a-f]{64}", digest)
                    or not 0 < item["size"] < 512 * 1024**2):
                continue
            version = ".".join(match.groups())
            if key == "VPX" and int(match[2]) < 7092:
                continue
            options.append(payloads.Payload(key, name, tag, digest[7:], item["size"], version, key))
    return sorted(options, key=lambda p: tuple(map(int, p.version.split("."))), reverse=True)


def release_feed(key):
    # /latest excludes betas. The releases feed includes the same Markdown as GitHub's page.
    req = Request(f"https://api.github.com/repos/{REPOS[key]}/releases?per_page=20",
                  headers={"User-Agent": "SPIKE2-VPX"})
    with net.urlopen(req, timeout=20) as response:
        return json.loads(response.read(8 * 1024**2))


def preferred(docs):
    """Trust only the Windows recommendation in the newest VPX release, never an older fallback."""
    doc = next((item for item in docs if not item.get("draft")
                and re.match(r"v?10\.\d+\.", item.get("tag_name", ""))), None)
    if not doc:
        raise ValueError("No published VPX release found. Check VPX & plugins for manual options.")
    recommendation = re.compile(r"Use the BGFX 64bit standalone build on Windows,\s*"
                                r"it['\u2019]?s the preferred setup there now:", re.I)
    lines = [line for line in (doc.get("body") or "").replace("*", "").splitlines()
             if recommendation.search(line)]
    urls = re.findall(r"https?://[^\s<>)\]]+", " ".join(lines))
    if len(lines) == len(urls) == 1:
        for asset in releases("VPX", [doc]):
            url = payloads.asset_url(asset, REPOS["VPX"])
            if urls[0] == url and any(item.get("browser_download_url") == url and item["name"] == asset.filename
                                      for item in doc["assets"]):
                return asset
    raise ValueError(f"Could not verify the preferred Windows ZIP in {doc['tag_name']}. "
                     "Use VPX & plugins for a manual selection.")


def latest():
    result = []
    for key in REPOS:
        choices = releases(key, release_feed(key))
        if not choices:
            raise ValueError(f"No compatible ZIP with a SHA-256 digest listed for {key}.")
        result.append(choices[0])
    return tuple(result)


def prepare_preferred(data, progress, screen):
    progress("Reading the VPX team's Windows recommendation on GitHub")
    asset = preferred(release_feed("VPX"))
    progress(f"Preparing preferred VPX {asset.version} with VPMU {VPMU.version}")
    return prepare(data, asset, VPMU, progress, screen=screen)


def fetch(data, asset, progress):
    path = data / "standalone/downloads" / asset.filename
    progress("Checking " + asset.filename)
    if not payloads.verify(path, asset)[0]:
        local = Path.home() / "Downloads" / asset.filename
        if local.is_file() and local.stat().st_size == asset.size:
            path.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=path.parent) as temp:
                candidate = Path(temp) / asset.filename
                shutil.copyfile(local, candidate)
                if payloads.verify(candidate, asset)[0]:
                    candidate.replace(path)
                    return path
        payloads.download(asset, str(path), repo=REPOS[asset.key],
                          progress=lambda n, total: progress("Downloading " + asset.key, n, total))
    return path


def unpack(path, output, plugin=False):
    seen, total = set(), 0
    with ZipFile(path) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            name = member.filename
            if "\\" in name or ":" in name or any(part in ("", ".", "..") or part.endswith((" ", "."))
                                                  for part in name.split("/")):
                raise ValueError("Invalid ZIP member name.")
            if plugin:
                name = name.partition("/")[2]
                if not (name.startswith("plugins/vpmu/") or name in ("scripts/cgc.vbs", "scripts/spike2.vbs")):
                    continue
            total += member.file_size
            if name.casefold() in seen or total > 2 * 1024**3:
                raise ValueError("Duplicate or oversized ZIP contents.")
            seen.add(name.casefold())
            destination = output / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, destination.open("xb") as target:
                shutil.copyfileobj(source, target, length=1024**2)


def clone_player(exe, output):
    """Copy only the runtime. Never bring across tables, user data or the old VPMU binaries."""
    for source in exe.parent.iterdir():
        if source.is_symlink() or source.is_junction():
            continue
        if source == exe or source.suffix.lower() == ".dll":
            shutil.copyfile(source, output / source.name)
        elif source.name.lower() in ("scripts", "assets", "plugins") and source.is_dir():
            def ignore(folder, names):
                return [name for name in names if name.lower() in (
                    "vpmu", "spike2lcd", "spike2.vbs", "cgc.vbs", "roms", "nvram", "cache", "tables")
                    or name.lower().endswith((".vpx", ".zip", ".raw", ".log"))
                    or (Path(folder) / name).is_symlink() or (Path(folder) / name).is_junction()]
            shutil.copytree(source, output / source.name, ignore=ignore)


def builds(data):
    return sorted((path.parent / EXE for path in (data / "standalone/players").glob("*/" + MARKER)
                   if (path.parent / EXE).is_file()), key=lambda exe: exe.parent.stat().st_mtime_ns, reverse=True)


def session_windows(exe, source, target, table, rom):
    """Adapt only untouched desktop presets. Older builds and custom layouts stay as configured."""
    import padvpx
    try:
        stamp = json.loads((exe.parent / MARKER).read_text())
        baseline = stamp.get("desktop_windows") if isinstance(stamp, dict) else None
    except (OSError, ValueError):
        return
    if not isinstance(baseline, dict) or not baseline:
        return
    current = padvpx.vpx_ini_values(source)
    for section, fields in baseline.items():
        if not isinstance(fields, dict) or any(
                current.get((section.lower(), key.lower()), ("", "", ""))[2] != str(value)
                for key, value in fields.items()):
            return
    windows = window_layout.windows(*window_layout.work_area(),
                                    playfield=window_layout.playfield_aspect(table),
                                    score=window_layout.score_aspect(rom.name, rom.title))
    for section, values in windows.items():
        padvpx.vpx_ini_set(values, section=section, path=target)


def desktop_settings(width, height, left=0, top=0):
    settings = window_layout.windows(width, height, left, top)
    settings["Player"].update(StartupWizardVersion=1, SyncMode=3, BGSet=2)
    settings.update(Frontend={"SetupDone": 1}, PlayerVR={"AskToTurnOn": 2},
                    Topper={"TopperOutput": 0})
    settings["Plugin.DOF"] = {"Enable": 0}
    for plugin in ("PinMAME", "B2S", "PUP", "Nixie", "VPMU"):
        settings["Plugin." + plugin] = {"Enable": 1}
    return settings


def prepare(data, player, plugin, progress, *, base_ini=None, lcd=None, screen=(1920, 1080)):
    """Publish a new side-by-side player only after checking every required component."""
    import padvpx
    import vpxsetup
    from spike2_vpx import vpmu
    root = data / "standalone/players"
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        stage = Path(temp) / "player"
        stage.mkdir()
        if isinstance(player, Path):
            if not vpxsetup.native_player_supported(player):
                raise ValueError("Choose a compatible Windows VPX 10.9 BGFX x64 player.")
            progress("Copying VPX runtime and bundled plugins")
            clone_player(player, stage)
        else:
            unpack(fetch(data, player, progress), stage)
        unpack(fetch(data, plugin, progress), stage, True)
        progress("Checking VPX, scripts and plugins")
        exe = stage / EXE
        version = vpxsetup.vpx_file_version(exe)
        if not vpxsetup.native_player_supported(exe):
            raise ValueError("Unsupported VPX standalone executable.")
        version = vpxsetup.dotted(version)
        if not isinstance(player, Path) and version != player.version:
            raise ValueError("VPX executable version does not match the selected release.")
        lcd = lcd or APP / "plugins/spike2lcd"
        if not (lcd / "plugin-spike2lcd64.dll").is_file():
            lcd = APP / "installer/build/spike2lcd/Release"
        folder = stage / "plugins/spike2lcd"
        folder.mkdir(exist_ok=True)
        for filename in vpxsetup.NATIVE_LCD_FILES:
            shutil.copyfile(lcd / filename, folder / filename)
        ini = stage / "VPinballX.ini"
        fresh = not (base_ini and base_ini.is_file())
        if not fresh:
            shutil.copyfile(base_ini, ini)
        else:
            for section, values in desktop_settings(*screen).items():
                padvpx.vpx_ini_set(values, section=section, path=ini)
        if not padvpx.vpx_ini_get(("Enable",), section="Plugin.Nixie", path=ini)["Enable"]:
            padvpx.vpx_ini_set({"Enable": 1}, section="Plugin.Nixie", path=ini)
        padvpx.vpx_ini_set({"Enable": 1}, section="Plugin.VPMU", path=ini)
        found = plugins(exe)
        required = ["vpmu", "nixie", "spike2lcd", "pinmame"]
        if not isinstance(player, Path):
            required.extend(["b2s", "pup"])
        for key in required:
            item = found.get(key)
            if not item or not item.available or item.path.parent != stage / "plugins":
                raise ValueError(f"Missing {key} plugin in standalone build.")
        if found["vpmu"].version != plugin.version:
            raise ValueError("The VPMU plugin version differs from the release.")
        for file in ("scripts/spike2.vbs", "scripts/cgc.vbs", "scripts/WPC.vbs", "plugins/nixie/layouts/lay16x9-lcd.nix"):
            if not (stage / file).is_file():
                raise ValueError(f"Missing {file}")
        vpmu.runtime(exe, ["-Ini", str(ini)])
        stamp = dict(vpx=version, vpmu=plugin.version, vpmu_sha256=plugin.sha256,
                     vpx_sha256=player.sha256 if not isinstance(player, Path) else payloads.file_sha256(player))
        if fresh:
            stamp["desktop_windows"] = window_layout.windows(*screen)
        (stage / MARKER).write_text(json.dumps(stamp, indent=2))
        destination = root / f"VPX-{version}_VPMU-{plugin.version}_{Path(temp).name}"
        stage.rename(destination)
    return destination / EXE
