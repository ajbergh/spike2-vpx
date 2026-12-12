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

from spike2_vpx import net, payloads, support

APP = Path(__file__).resolve().parents[1]
REPOS = {"VPX": "vpinball/vpinball", "VPMU": "VPMUnleashed/vpmu"}
VPX = payloads.Payload("VPX", "VPinballX_BGFX-10.9.0-7267-6a54969e2-windows-standalone-x64-Release.zip",
                       "v10.9.0-7267-6a54969e2", "7f8590454f7a4179ffe8049480bc2c63484021fd1d87a510243471655673830f",
                       122604183, "10.9.0.7267", "VPX Standalone")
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
            digest = item.get("digest") or ""
            if (not match or not re.fullmatch("sha256:[0-9a-f]{64}", digest)
                    or not 0 < item["size"] < 512 * 1024**2):
                continue
            version = ".".join(match.groups())
            if key == "VPX" and int(match[2]) < 7092:
                continue
            options.append(payloads.Payload(key, name, tag, digest[7:], item["size"], version, key))
    return sorted(options, key=lambda p: tuple(map(int, p.version.split("."))), reverse=True)


def latest():
    result = []
    for key, repo in REPOS.items():
        req = Request(f"https://api.github.com/repos/{repo}/releases?per_page=20",
                      headers={"User-Agent": "SPIKE2-VPX"})
        with net.urlopen(req, timeout=20) as response:
            choices = releases(key, json.loads(response.read(8 * 1024**2)))
        if not choices:
            raise ValueError(f"No compatible ZIP with a SHA-256 digest listed for {key}.")
        result.append(choices[0])
    return tuple(result)


def fetch(data, asset, progress):
    path = data / "standalone/downloads" / asset.filename
    progress("Checking " + asset.filename)
    if not payloads.verify(path, asset)[0]:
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


def prepare(data, player, plugin, progress, *, base_ini=None, lcd=None):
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
        if base_ini and base_ini.is_file():
            shutil.copyfile(base_ini, ini)
        else:
            padvpx.vpx_ini_set({"Enable": 0}, section="Plugin.DOF", path=ini)
            padvpx.vpx_ini_set({"ScoreViewOutput": 1, "ScoreViewWidth": 512, "ScoreViewHeight": 288},
                               section="ScoreView", path=ini)
        if not padvpx.vpx_ini_get(("Enable",), section="Plugin.Nixie", path=ini)["Enable"]:
            padvpx.vpx_ini_set({"Enable": 1}, section="Plugin.Nixie", path=ini)
        padvpx.vpx_ini_set({"Enable": 1}, section="Plugin.VPMU", path=ini)
        found = plugins(exe)
        for key in ("vpmu", "nixie", "spike2lcd", "pinmame"):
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
        (stage / MARKER).write_text(json.dumps(stamp, indent=2))
        destination = root / f"VPX-{version}_VPMU-{plugin.version}_{Path(temp).name}"
        stage.rename(destination)
    return destination / EXE
