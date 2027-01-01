"""VPX Standalone ZIP distributions, plugin discovery and app-owned player profiles."""

from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPException
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import time
import tomllib
from urllib.request import Request
from zipfile import ZipFile

from spike2_vpx import net, payloads, support, vpx

REPOS = {"VPX": "vpinball/vpinball", "VPMU": "VPMUnleashed/vpmu"}
VPX = payloads.Payload("VPX", "VPinballX_BGFX-10.9.0-7267-6a54969e2-windows-standalone-x64-Release.zip",
                       "v10.9.0-7267-6a54969e2", "7f8590454f7a4179ffe8049480bc2c63484021fd1d87a510243471655673830f",
                       122604183, "10.9.0.7267")
VPMU = payloads.Payload("VPMU", "VPMU-v1.4.7-windows-x64.zip", "v1.4.7",
                        "ba5b0df01aee60af85a1ca5602aac58b2f2e267663c13b3b435f335029cf54f7",
                        10586451, "1.4.7")
EXE = "VPinballX_BGFX64.exe"
MARKER = "spike2-standalone.json"
# Every file the release ZIP puts in plugins/vpmu. Names with a slash are subfolders of it.
PLUGIN_FILES = ("plugin.cfg", "plugin-vpmu64.dll", "vpmu64.dll", "libEGL.dll", "libGLESv2.dll",
                "elf_host.exe", "ftd2xx.dll", "ftd2xx32.dll",
                "pinproc.pyd", "pinproc.pyd.LICENSE.txt",
                "pinproc.cp314-win_amd64.pyd", "pinproc.cp314-win_amd64.pyd.LICENSE.txt",
                "proc_host.py", "spooky_host.exe", "vpmu_fast_gd.dll",
                "mpf/vpmu_fast_link/__init__.py", "mpf/vpmu_fast_link/protocol_vpmu.py",
                "mpf/vpmu_mpf.py", "mpf/vpmu_mpf_bundle.py", "mpf/vpmu_mpf_zip.dll",
                "mpf/vpmu_set_zip.py")
# Files every release has. A release from before a newer runtime file leaves that file untouched.
REQUIRED_PLUGIN_FILES = ("plugin.cfg", "plugin-vpmu64.dll", "vpmu64.dll", "libEGL.dll", "libGLESv2.dll")
SYSTEM_SCRIPTS = ("spike2.vbs", "cgc.vbs")
ANGLE_NOTICE = "ANGLE-NOTICES.txt"
MODES = ("Disabled", "Floating", "Embedded in playfield")


@dataclass(frozen=True)
class Plugin:
    id: str
    version: str
    path: Path
    available: bool


def preferences(exe, args=()):
    return vpx.cli_pref_path(exe, args) or Path(vpx.vpx_ini_path()).parent / "10.9"


def read_plugin(cfg):
    try:
        doc = tomllib.loads(cfg.read_text(encoding="utf-8-sig"))
        info = doc["configuration"]
        name = info["id"]
        if not re.fullmatch(r"[\w.-]+", name):
            return None
        libs = doc.get("libraries", {})
        dll = libs.get("windows.x64") or libs.get("windows", {}).get("x64")
        if name.casefold() == "vpmu" and str(dll).casefold() != "plugin-vpmu64.dll":
            return None
        return Plugin(name, str(info.get("version", "?")), cfg.parent,
                      bool(dll and (cfg.parent / dll).is_file()))
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        return None


def plugins(exe, args=()):
    """An executable-local plugin takes precedence over the roaming copy."""
    result = {}
    for folder in (exe.parent, preferences(exe, args)):
        for cfg in sorted((folder / "plugins").glob("*/plugin.cfg")):
            if entry := read_plugin(cfg):
                result.setdefault(entry.id.casefold(), entry)
    if "vpmu" in result and result["vpmu"].path != vpmu_paths(exe, args)[0]:
        # An invalid player-local configuration shadows a valid roaming copy.
        del result["vpmu"]
    return result


def profile(data, exe):
    token = hashlib.sha256(str(exe.resolve()).casefold().encode()).hexdigest()[:20]
    return data / "standalone/profiles" / (token + ".ini")


def source_ini(data, exe, args=""):
    private = profile(data, exe)
    if private.is_file():
        return private
    if (exe.parent / MARKER).is_file():
        return exe.parent / "VPinballX.ini"
    return vpx.effective_ini(exe, args)


def arguments(data, exe, custom):
    private = profile(data, exe)
    managed = (exe.parent / MARKER).is_file()
    if not managed and not private.is_file():
        return custom
    args = vpx.strip_ini_args(vpx.split_vpx_arguments(custom))
    if managed and not vpx.cli_pref_path(exe, args):
        prefs = data / "standalone/preferences"
        prefs.mkdir(parents=True, exist_ok=True)
        args.extend(["-PrefPath", str(prefs)])
    args.extend(["-Ini", str(source_ini(data, exe, custom))])
    return subprocess.list2cmdline(args)


def save_profile(data, exe, source, changes):
    """Apply just the edited fields to a private copy, preserving other sections."""
    target = profile(data, exe)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        copy = Path(tmp) / "profile.ini"
        if source.is_file():
            shutil.copyfile(source, copy)
        else:
            copy.touch()
        for section, values in changes.items():
            vpx.vpx_ini_set(values, section=section, path=copy)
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
        if not isinstance(doc, dict) or not isinstance(doc.get("assets"), list):
            continue
        tag = doc.get("tag_name", "")
        if doc.get("draft") or not isinstance(tag, str) or not re.fullmatch(r"v[\w.-]+", tag):
            continue
        for item in doc["assets"]:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            name = item["name"]
            match = re.fullmatch(pattern, name)
            digest = item.get("digest") or ""
            if (not match or not isinstance(digest, str) or not re.fullmatch("sha256:[0-9a-f]{64}", digest)
                    or type(item.get("size")) is not int
                    or not 0 < item["size"] < 512 * 1024**2):
                continue
            version = ".".join(match.groups())
            if key == "VPMU" and (doc.get("prerelease") or tag != "v" + version):
                continue
            if key == "VPX" and int(match[2]) < 7092:
                continue
            options.append(payloads.Payload(key, name, tag, digest[7:], item["size"], version))
    return sorted(options, key=lambda p: tuple(map(int, p.version.split("."))), reverse=True)


def version_number(version):
    if re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,9}){2}", version):
        return tuple(map(int, version.split(".")))
    return ()


def plugin_status(installed, target, checked):
    if not installed:
        return "VPMU missing or unreadable"
    if not installed.available:
        return "VPMU plugin DLL missing"
    current = version_number(installed.version)
    if not current:
        return "VPMU version unknown"
    offered = version_number(target.version)
    if current < offered:
        status = "Update available"
    elif current > offered:
        status = "Newer than download"
    else:
        status = "Up to date" if checked else "Matches pinned version"
    return f"Installed VPMU {installed.version} · {status}"


def latest_asset(key):
    endpoint = "releases/latest" if key == "VPMU" else "releases?per_page=20"
    req = Request(f"https://api.github.com/repos/{REPOS[key]}/{endpoint}",
                  headers={"User-Agent": "SPIKE2-VPX"})
    with net.urlopen(req, timeout=20) as response:
        docs = json.loads(response.read(8 * 1024**2))
    if key == "VPMU":
        docs = [docs]
    choices = releases(key, docs) if isinstance(docs, list) else []
    if not choices:
        raise ValueError(f"No compatible ZIP with a SHA-256 digest listed for {key}.")
    return choices[0]


@dataclass(frozen=True)
class ReleaseCheck:
    # Cached metadata is for display only. Downloads require a live or pinned digest.
    version: str = ""
    checked_at: int = 0
    error: str = ""
    asset: payloads.Payload | None = None

    @classmethod
    def cached(cls, settings):
        record = settings.get("vpmu_release_check")
        if isinstance(record, dict):
            version, stamp = record.get("version"), record.get("checked_at")
            if (isinstance(version, str) and version_number(version)
                    and type(stamp) is int and 0 < stamp <= time()):
                return cls(version, stamp)
        return cls()

    def fresh(self):
        return bool(self.version) and 0 <= time() - self.checked_at < 86400

    def refresh(self):
        try:
            asset = latest_asset("VPMU")
        except (OSError, HTTPException):
            return ReleaseCheck(self.version, self.checked_at, "Offline or GitHub unavailable")
        except (ValueError, RecursionError):
            return ReleaseCheck(self.version, self.checked_at, "No verified release available")
        return ReleaseCheck(asset.version, int(time()), asset=asset)

    def summary(self):
        text = self.error
        if self.version:
            stamp = datetime.fromtimestamp(self.checked_at).strftime("%Y-%m-%d %H:%M")
            source = "Last known" if self.error or not self.fresh() else "Latest"
            text = " · ".join(filter(None, (text, f"{source} VPMU {self.version} · Checked {stamp}")))
        return text

    def update_available(self, installed):
        return bool(installed and () < version_number(installed.version) < version_number(self.version))


def fetch(data, asset, progress):
    path = data / "standalone/downloads" / asset.filename
    progress("Checking " + asset.filename)
    if not payloads.verify(path, asset)[0]:
        payloads.download(asset, str(path), repo=REPOS[asset.key],
                          progress=lambda n, total: progress("Downloading " + asset.key, n, total))
    return path


def vpmu_paths(exe, args):
    """Use the same player-first search order for verification and launch."""
    prefs = preferences(exe, args)
    local = exe.parent / "plugins/vpmu"
    profile = prefs / "plugins/vpmu"
    installed = [p for p in (local, profile) if (p / "plugin.cfg").is_file()]
    return (installed or [local])[0], prefs, len(set(installed)) > 1


def system_script(exe, prefs, name, table=None):
    if table and (table.parent / name).is_file():
        return table.parent / name
    local = exe.parent / "scripts" / name
    return local if local.is_file() else prefs / "scripts" / name


def script_warnings(exe, args, table, loader):
    override = table.parent / loader
    if not override.is_file():
        return []
    installed = system_script(exe, preferences(exe, args), loader)
    if not installed.is_file():
        reason = "There is no player script to compare it with."
    elif payloads.file_sha256(override) != payloads.file_sha256(installed):
        reason = f"It differs from {installed}."
    else:
        return []
    return [f"VPX will use {override} beside the table. {reason} Only run this script if you trust it."]


@dataclass(frozen=True)
class FileComparison:
    path: Path
    installed_sha256: str | None
    release_sha256: str
    release: Path | None = None  # path in the release ZIP, for the staged source

    @property
    def action(self):
        if self.installed_sha256 is None:
            return "Add"
        return "Keep" if self.installed_sha256 == self.release_sha256 else "Replace"


@dataclass(frozen=True)
class RepairPreview:
    files: tuple[FileComparison, ...]
    duplicate: bool

    def differences(self):
        issues = []
        if self.duplicate:
            issues.append("Two VPMU installations found. The player copy takes precedence.")
        for item in self.files:
            if item.action == "Add":
                issues.append(f"Missing file · Add {item.path}")
            elif item.action == "Replace":
                issues.append(f"Different content · Replace {item.path}")
        return issues

    def summary(self):
        actions = [item.action for item in self.files]
        return " · ".join(f"{name} {actions.count(name)}" for name in ("Add", "Replace", "Keep"))


def verify_vpmu(data, exe, args, asset, progress):
    """Compare the selected player with a verified ZIP without writing to VPX."""
    archive = fetch(data, asset, progress)
    with TemporaryDirectory(dir=archive.parent) as folder:
        reference = Path(folder)
        unpack(archive, reference, plugin=True)
        return compare_vpmu(exe, args, reference)


def release_path(name):
    return Path("scripts" if name in SYSTEM_SCRIPTS else "plugins/vpmu") / name


def compare_vpmu(exe, args, reference):
    plugin, prefs, duplicate = vpmu_paths(exe, args)
    files = []
    for name in (*PLUGIN_FILES, *SYSTEM_SCRIPTS, ANGLE_NOTICE):
        expected = reference / release_path(name)
        if not expected.is_file():
            if name not in REQUIRED_PLUGIN_FILES and name not in SYSTEM_SCRIPTS:
                continue
            raise ValueError(f"The release ZIP does not contain {name}.")
        actual = plugin / name
        if name in SYSTEM_SCRIPTS:
            actual = system_script(exe, prefs, name)
            if not actual.exists():
                actual = plugin.parent.parent / "scripts" / name
        if actual.exists() and not actual.is_file():
            raise ValueError(f"Expected a file at {actual}. Resolve the path conflict before repair.")
        current = payloads.file_sha256(actual) if actual.is_file() else None
        files.append(FileComparison(actual, current, payloads.file_sha256(expected), release_path(name)))
    return RepairPreview(tuple(files), duplicate)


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


def prepare(data, player, plugin, progress, *, base_ini=None):
    """Publish a new side-by-side player only after checking every required component."""
    from spike2_vpx import vpmu
    root = data / "standalone/players"
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        stage = Path(temp) / "player"
        stage.mkdir()
        if isinstance(player, Path):
            if not vpx.native_player_supported(player):
                raise ValueError("Choose a compatible Windows VPX 10.9 BGFX x64 player.")
            progress("Copying VPX runtime and bundled plugins")
            clone_player(player, stage)
        else:
            unpack(fetch(data, player, progress), stage)
        unpack(fetch(data, plugin, progress), stage, True)
        progress("Checking VPX, scripts and plugins")
        exe = stage / EXE
        version = vpx.vpx_file_version(exe)
        if not vpx.native_player_supported(exe):
            raise ValueError("Unsupported VPX standalone executable.")
        version = vpx.dotted(version)
        if not isinstance(player, Path) and version != player.version:
            raise ValueError("VPX executable version does not match the selected release.")
        ini = stage / "VPinballX.ini"
        if base_ini and base_ini.is_file():
            shutil.copyfile(base_ini, ini)
        else:
            vpx.vpx_ini_set({"Enable": 0}, section="Plugin.DOF", path=ini)
            vpx.vpx_ini_set({"ScoreViewOutput": 1, "ScoreViewWidth": 512, "ScoreViewHeight": 288},
                               section="ScoreView", path=ini)
        if not vpx.vpx_ini_get(("Enable",), section="Plugin.Nixie", path=ini)["Enable"]:
            vpx.vpx_ini_set({"Enable": 1}, section="Plugin.Nixie", path=ini)
        vpx.vpx_ini_set({"Enable": 1}, section="Plugin.VPMU", path=ini)
        found = plugins(exe)
        for key in ("vpmu", "nixie", "pinmame"):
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
