"""Build a clean, profile-separated Windows community test ZIP from pinned components."""

import argparse
from hashlib import sha256
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

import platform_catalog
import stage_patcher

ROOT = Path(__file__).resolve().parents[2]


def copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def python_bundle(target):
    base = Path(sys.base_prefix)
    if sys.version_info[:2] != (3, 13) or sys.maxsize < 2**32 or sys.platform != "win32":
        raise ValueError("Build using Windows x64 Python 3.13")
    for name in ("python.exe", "pythonw.exe", "python3.dll", "python313.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "LICENSE.txt"):
        copy(base / name, target / name)
    for name in ("tcl", "DLLs", "Lib"):
        shutil.copytree(base / name, target / name, ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "site-packages", "test", "tests", "idlelib", "ensurepip", "*.pdb"))
    site = target / "Lib/site-packages"
    for spec in (ROOT / "requirements-windows.txt").read_text().splitlines() + ["cffi", "pycparser"]:
        name, _, version = spec.partition("==")
        dist = distribution(name)
        if version and version != dist.version:
            raise ValueError(f"Install {spec} first")
        for entry in dist.files:
            if ".." in entry.parts or entry.is_absolute() or entry.suffix == ".pyc" or entry.name == "direct_url.json":
                continue
            copy(Path(dist.locate_file(entry)), site / entry)
    (target / "python313._pth").write_text(".\nDLLs\nLib\nLib/site-packages\n..\nimport site\n", encoding="ascii")


def stage(args, folder):
    for name in ("Spike2Vpx.pyw", "Play-Spike2Vpx.ps1", "spike2_vpx_setup.py", "spike2_vpx_uninstall.py",
                 "assets/spike2_vpx.ico", "VERSION", "LICENSE", "LEGAL.md", "Docs/User-Guide.md",
                 "Docs/Supported-Tables.md", "catalogs/pad.json", "catalogs/vpmu.json", "catalogs/vpmu-drivers.json"):
        copy(ROOT / name, folder / name)
    for prefix in ("CommunityPatches", "VRRooms"):
        path = max((ROOT / "catalogs").glob(prefix + "-*.json"))
        copy(path, folder / "catalogs" / path.name)
    for path in [*(ROOT / "spike2_vpx").glob("*.py"), *(ROOT / "assets/backglasses").glob("*.png")]:
        copy(path, folder / path.relative_to(ROOT))
    tracked = subprocess.check_output(["git", "ls-files", "tools/spike2_emu/vpx"], cwd=ROOT, text=True)
    for path in tracked.splitlines():
        if Path(path).suffix in (".py", ".vbs", ".md", ".json"):
            copy(ROOT / path, folder / path)
    for name in ("cablights coilmap devicexy gameinfo mechguard nbdir nbobjs nodecensus padisplay padpath "
                 "padsw parts swelf swnames swstruct swtable valsite").split():
        path = Path("tools/spike2_emu") / (name + ".py")
        copy(ROOT / path, folder / path)
    engine = args.engine.resolve()
    manifest = json.loads((engine / "manifest.json").read_text(encoding="utf-8-sig"))
    for name in ("hwshim.c", "alsastub.c", "gststub.c", "gstvid.c", "padvid.h"):
        if digest(ROOT / "tools/spike2_emu" / name) != manifest["guest_sources"][name]:
            raise ValueError(f"Native guest source mismatch: {name}")
    # The official Windows CI checkout uses CRLF for the patch.
    patch = (ROOT / "tools/native-engine/unspike.patch").read_bytes().replace(b"\r\n", b"\n")
    if manifest["patch"] not in {sha256(patch).hexdigest(), sha256(patch.replace(b"\n", b"\r\n")).hexdigest()}:
        raise ValueError("The native engine patch does not match this checkout.")
    for filename, expected in manifest["files"].items():
        source = (engine / filename).resolve()
        if not source.is_relative_to(engine) or digest(source) != expected:
            raise ValueError(f"Engine mismatch {filename}")
        copy(source, folder / "native-engine" / source.relative_to(engine))
    copy(engine / "manifest.json", folder / "native-engine/manifest.json")
    for name in ("plugin.cfg", "plugin-spike2lcd64.dll"):
        copy(args.lcd / name, folder / "plugins/spike2lcd" / name)
    builder = args.builder / "vpmu-rombuilder.exe"
    if platform_catalog.export(builder.resolve()) != json.loads((folder / "catalogs/vpmu.json").read_bytes()):
        raise ValueError("Builder and catalog disagree")
    copy(builder, folder / builder.name)
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        copy(args.builder / "licenses/vpmu" / name, folder / "licenses/vpmu" / name)
    if args.version:
        (folder / "VERSION").write_text(args.version + "\n", encoding="ascii")
    if args.staged_tools:
        # The installer has already checked both upstream archive digests.
        for name in ("vpmu-patcher", "vpmu-rom-builder"):
            shutil.copytree(args.builder / name, folder / name)
    else:
        stage_patcher.stage(folder, args.patcher)
        stage_patcher.stage_rom_builder(folder, args.rom_builder)
    python_bundle(folder / "python")
    (folder / "portable-profile.txt").write_text("Use Profile for exported launchers.\n", encoding="ascii")
    (folder / "Start SPIKE 2 VPX.cmd").write_text(
        '@echo off\nsetlocal DisableDelayedExpansion\ncd /d "%~dp0"\n'
        'set "S2V_INSTALLED_DATA=%LOCALAPPDATA%\\Spike2Vpx"\n'
        'set "LOCALAPPDATA=%~dp0Profile"\nset "SPIKE2_VPMU_PATCHER="\n'
        'start "" "%~dp0python\\pythonw.exe" -B "%~dp0Spike2Vpx.pyw"\n', encoding="ascii")
    (folder / "READ ME.txt").write_text(
        "SPIKE 2 VPX | Windows x64 community test build\n\n"
        "Extract the whole folder to a writable local directory. Run Start SPIKE 2 VPX.cmd.\n"
        "Games > Migrate to VPMU reads an existing SPIKE 2 VPX or UnSpike folder. Keep the source cards.\n"
        "This launcher stores app settings and caches in Profile beside the launcher.\n"
        "First run: Use new prepares a windowed VPX and VPMU copy. Use installed lets you choose your player.\n"
        "Use new keeps the current VPX and controller registration intact. Controller changes in Setup are shared.\n"
        "Games > Port map to VPMU exports wiring. Supported Tables > VPMU ROM Builder handles folders.\n"
        "Review Setup before making changes. Use copies of your tables and trusted patches.\n"
        "Setup > Use preferred VPX reads the current GitHub recommendation and selects a new desktop copy.\n"
        "5 credit, 1 start, Shift flippers, Enter launch, F12 live settings. For custom setups use VPX & plugins.\n"
        "For help use Setup > Support bundle. Review the preview before sharing the ZIP.\n"
        "No tables, ROMs or card images are supplied.\n"
        "Use VPX BGFX x64 with VPMU enabled for VPMU games. See Docs/User-Guide.md.\n"
        "Chicago Gaming and FunHouse 2.0 playback need testing on real tables.\n"
        "Share only the original ZIP. A used Profile can contain private paths and game files.\n",
        encoding="ascii")
    hashes = {path.relative_to(folder).as_posix(): digest(path) for path in sorted(folder.rglob("*")) if path.is_file()}
    (folder / "checksums.json").write_text(json.dumps(hashes, indent=2), encoding="ascii")


def smoke(folder, profile):
    env = dict(os.environ, LOCALAPPDATA=str(profile), APPDATA=str(profile), USERPROFILE=str(profile),
               SPIKE2_VPMU_PATCHER=str(folder / "vpmu-patcher"))
    subprocess.run([folder / "python/python.exe", "-B", "-c", """
import runpy, tkinter as tk, win32com.client, sounddevice, olefile, pythoncom
from Crypto.Hash import MD2
from pathlib import Path
from unittest.mock import patch
app = runpy.run_path('Spike2Vpx.pyw')
from spike2_vpx import vpmu, vpmu_patch
from spike2_vpx_setup import Setup
setup = Setup()
assert setup.check_native_runtime().state == 'Ready'
assert vpmu.catalog() and 'vpmu-patcher' in vpmu_patch.invoke('--help')
root=tk.Tk()
root.withdraw()
Window=app['PlayerWindow']
from spike2_vpx import standalone_ui, platforms
assert platforms.drivers()['king_kong_pro']['lcd'] == [1360, 768]
assert Path("vpmu-rom-builder/Build-RomSet.ps1").is_file()
app['configure_style'](root)
assert standalone_ui.needs_choice(setup)
welcome = standalone_ui.Welcome(root, setup, lambda new: None)
assert [btn['text'] for btn in welcome.buttons] == ['Use new', 'Use installed']
with patch.object(standalone_ui.filedialog, 'askopenfilename', return_value=''):
    welcome.buttons[1].invoke()
assert not setup.settings.get('vpx_exe')
assert not standalone_ui.needs_choice(Setup())
welcome.later.invoke()
assert not welcome.page.winfo_exists()
assert not standalone_ui.needs_choice(Setup())
with patch.object(Window, 'check_again'):
    window=Window(root, setup)
    window.filter_supported_tables()
    assert len(window.catalog_rows)>100
    window.collection.refresh()
    window.dif.select(False)
    from spike2_vpx.standalone_ui import Manager
    dialog = Manager(window)
    dialog.win.destroy()
    migration = window.collection.migrate()
    migration.reset()
    assert migration.all.instate(["disabled"])
    migration.close()
    window.preview_support()
    bundle = next(t for t in root.winfo_children() if isinstance(t, tk.Toplevel) and t.title() == "Support bundle")
    from tkinter import ttk
    def descendants(parent):
        for child in parent.winfo_children():
            yield child
            yield from descendants(child)
    tabs = next(t for t in descendants(bundle) if isinstance(t, ttk.Notebook))
    toggle = next(t for t in descendants(bundle) if isinstance(t, ttk.Checkbutton))
    assert len(tabs.tabs()) == 2
    with patch.object(app['support'], 'report', return_value='Test diagnostic'):
        toggle.invoke()
        assert len(tabs.tabs()) == 3
        toggle.invoke()
        assert len(tabs.tabs()) == 2
    bundle.destroy()
    print('Standalone smoke passed',len(window.catalog_rows),len(vpmu.catalog()))
    window.preview_executor.shutdown(wait=False)
root.destroy()
"""], cwd=folder, env=env, check=True, timeout=90)


def verify_extracted(folder, version):
    if (folder / "VERSION").read_text(encoding="ascii").strip() != version:
        raise ValueError("Portable version does not match the requested build")
    expected = json.loads((folder / "checksums.json").read_bytes())
    actual = {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*")
              if p.is_file() and p != folder / "checksums.json"}
    if actual != expected:
        raise ValueError("Portable archive failed manifest verification")


def build(args):
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        folder = work / "SPIKE2-VPX"
        stage(args, folder)
        archive = work / "portable.zip"
        with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=5) as package:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    package.write(path, path.relative_to(work))
        with ZipFile(archive) as package:
            package.extractall(work / "test")
        extracted = work / "test" / folder.name
        verify_extracted(extracted, args.version or (ROOT / "VERSION").read_text().strip())
        smoke(extracted, work / "test-profile")
        archive.rename(output)
    checksum = digest(output)
    output.with_suffix(".zip.sha256").write_text(f"{checksum}  {output.name}\n", encoding="ascii")
    print(output, checksum)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("engine", "lcd", "builder", "output", "patcher"):
        parser.add_argument("--" + name, type=Path, required=name != "patcher")
    parser.add_argument("--rom-builder", type=Path)
    parser.add_argument("--version", help="Override the bundled VERSION for a release build")
    parser.add_argument("--staged-tools", action="store_true", help="Reuse installer tools under --builder")
    args = parser.parse_args()
    if args.staged_tools and (args.patcher or args.rom_builder):
        parser.error("--staged-tools cannot be combined with upstream archives")
    build(args)
