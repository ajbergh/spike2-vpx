"""Setup checks and actions for the standalone Windows player."""

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import base64
import json
import logging
import os
import re
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile

from spike2_vpx import payloads, runtime, storage, wsl_up

APP = Path(__file__).resolve().parent
RIG = APP / "tools" / "spike2_emu"
KIT = RIG / "vpx"
sys.path.insert(0, str(KIT))
import native_session  # noqa: E402
import vpxsetup  # noqa: E402

DISTRO = "SPIKE2-VPX"
REINSTALL_RUNTIME = "reinstall_runtime"
VPX_DEFAULT_DIR = Path(r"C:\vPinball\VisualPinbal")
VPX_NATIVE_RELEASES = "https://github.com/vpinball/vpinball/releases"
VPX_RELEASE = "https://github.com/vpinball/vpinball/releases/tag/v10.8.0-2051-28dd6c3"
VIRTUALIZATION_HELP = "https://support.microsoft.com/en-us/windows/experience/enable-virtualization-on-windows"
VIRTUALIZATION_GUIDANCE = (
    "WSL 2 could not use hardware virtualization. In Task Manager → Performance → CPU, "
    "check Virtualization. If disabled, enable Intel VT-x or AMD-V (SVM Mode) in your PC's "
    "BIOS/UEFI, then restart and reopen the app. On a virtual machine, check nested "
    "virtualization on the host."
)
# WSLg creates its sockets a few seconds after WSL starts a stopped distro,
# which it does after a few idle minutes, so the session check waits for them.
WSLG_WAIT = 15
WSLG_X11 = "/mnt/wslg/.X11-unix"
# $1 seconds to wait, $2 the X11 socket folder. Prints what is still missing.
WSLG_SESSION = r'''
n=$1
while :; do
    missing=
    [ -n "$DISPLAY" ] && [ -S "$2/X0" ] || missing=display
    [ -S "${PULSE_SERVER#unix:}" ] || missing="${missing:+$missing }audio"
    [ -z "$missing" ] && exit 0
    n=$((n - 1))
    [ "$n" -gt 0 ] || break
    sleep 1
done
echo "$missing"
exit 1
'''
ROWS = {
    "wsl": "WSL 2",
    "wslg": "WSLg display and audio",
    "runtime": "SPIKE 2 runtime",
    "vpx": "Visual Pinball X",
    "controller": "Table controller",
}


@dataclass(frozen=True)
class Check:
    state: str
    detail: str
    action: str = ""
    missing_disk: Path | None = None


def missing_runtime_mount(detail, disk):
    detail = detail.casefold()
    path = re.escape(" ".join(str(disk).casefold().split()))
    return (
        re.search(path + r"['\"’”]", detail) is not None
        and re.search(r"\bwsl/service/createinstance/mount(?:disk|vhd)/(?:hcs/)?"
                      r"error_(?:path|file)_not_found\b", detail) is not None
    )


def empty_runtime_folder(folder):
    """Accept an empty or missing directory on a reachable drive."""
    if not folder.is_absolute() or folder == Path(folder.anchor):
        return False
    try:
        Path(folder.anchor).stat()
        try:
            info = folder.lstat()
        except FileNotFoundError:
            return True
        return (stat.S_ISDIR(info.st_mode)
                and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and next(folder.iterdir(), None) is None)
    except OSError:
        return False


def needs_virtualization(detail):
    text = detail.casefold()
    return any(code in text for code in (
        "hcs_e_hyperv_not_installed", "0x80370102", "wsl_e_wsl2_not_supported",
    ))


def run(command, timeout=30):
    return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          env=dict(os.environ, WSL_UTF8="1"), timeout=timeout)


def boot_session():
    out = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
               "(Get-CimInstance Win32_OperatingSystem -ErrorAction Stop)"
               ".LastBootUpTime.ToUniversalTime().Ticks"])
    boot = out.stdout.decode("ascii", "replace").strip()
    if out.returncode or not boot.isdigit():
        raise RuntimeError("Windows did not report its current boot session.")
    return boot


def elevated(exe, args, timeout):
    def ps_literal(value):
        return "'" + str(value).replace("'", "''") + "'"

    arguments = subprocess.list2cmdline([str(arg) for arg in args])
    command = (
        f"$ErrorActionPreference='Stop'; "
        f"$p=Start-Process -FilePath {ps_literal(exe)} -ArgumentList "
        f"{ps_literal(arguments)} -Verb RunAs -Wait -PassThru -WindowStyle Hidden; "
        "exit $p.ExitCode"
    )
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    return run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                encoded], timeout=timeout)


def distro_registration():
    record = wsl_up.distribution_record(DISTRO)
    if record is None:
        return None
    path, version = record
    return Path(path), version


def _game_pairing(row):
    if not isinstance(row, dict):
        return None
    pairing = row.get("title"), row.get("image"), row.get("table", "")
    if all(isinstance(value, str) for value in pairing):
        return pairing
    return None


class Setup:
    def __init__(self, data=None, *, log_to_file=True):
        self.data = Path(data or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Spike2Vpx")
        self.log_path = self.data / "logs" / "setup.log"
        self.platform_log = self.log_path.with_name("wsl-platform.log")
        self.controller_log = self.log_path.with_name("controller-registration.log")
        self.settings_path = self.data / "setup.json"
        # The window holds its lock while open, so saving settings locks
        # another file: the window's lock would block the window's own saves.
        self.window_lock_path = self.data / "setup.lock"
        self.settings_lock_path = self.data / "settings.lock"
        self.log = logging.Logger("spike2-vpx-setup")
        if log_to_file:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(self.log_path, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            self.log.addHandler(handler)
        self.settings = self._read_settings()
        self.vr = "", "Setup has not checked Visual Pinball X yet."

    @property
    def runtime_dir(self):
        return storage.installed_folder(APP, "runtime") or self.data / "runtime"

    def owns_runtime(self, base):
        base = base.resolve()
        saved = self.settings.get("runtime_dir")
        if isinstance(saved, str) and saved:
            return base == Path(saved).resolve()
        # Older installers used this location and did not record it in setup.json.
        return base in (self.runtime_dir.resolve(), (self.data / "runtime").resolve())

    def _read_settings(self):
        try:
            settings = json.loads(self.settings_path.read_text(encoding="utf-8"))
            return settings if isinstance(settings, dict) else {}
        except (OSError, ValueError):
            return {}

    @contextmanager
    def _settings_lock(self):
        """Serialize settings read-modify-write operations across app instances."""
        # Lock a stable file because writing setup.json replaces its directory entry.
        with self.settings_lock_path.open("a+b") as file:
            file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(file.fileno(), fcntl.LOCK_EX)
            yield

    def save(self, *, preserve_play_history=True):
        with self._settings_lock():
            settings = self.settings
            games = settings.get("games")
            if preserve_play_history and isinstance(games, list):
                recent_games = self._read_settings().get("games")
                if isinstance(recent_games, list):
                    history = {}
                    for row in recent_games:
                        if isinstance(row, dict) and isinstance(row.get("last_played"), str):
                            key = _game_pairing(row)
                            if key is not None:
                                history[key] = max(history.get(key, ""), row["last_played"])
                    merged = []
                    for row in games:
                        key = _game_pairing(row)
                        if key in history:
                            played = row.get("last_played")
                            if not isinstance(played, str) or played < history[key]:
                                row = {**row, "last_played": history[key]}
                        merged.append(row)
                    settings = {**settings, "games": merged}
            self._write_settings(settings)
            self.settings = settings

    def update_settings(self, change):
        """Apply a change to the latest settings under the same lock as save."""
        with self._settings_lock():
            settings = self._read_settings()
            if change(settings):
                self._write_settings(settings)
            self.settings = settings

    def _write_settings(self, settings):
        with NamedTemporaryFile(mode="w", dir=self.data, encoding="utf-8",
                                suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            json.dump(settings, file, indent=2)
        try:
            temporary.replace(self.settings_path)
        finally:
            temporary.unlink(missing_ok=True)

    def choose_vpx(self, path):
        """Save the chosen VPX executable, or the preferred player in a folder.
        Any other file stands for the folder it is in."""
        chosen = Path(path).resolve()
        native = bool(native_session.configured_runtime())
        if chosen.is_file() and vpxsetup.vpx_player(chosen):
            folder, exe = chosen.parent, chosen
        else:
            folder = chosen.parent if chosen.is_file() else chosen
            saved = self._saved_vpx_executable(folder)
            if native and not vpxsetup.vpx_is_bgfx(saved):
                saved = None
            preferred = vpxsetup.vpx_exe_for(str(folder))
            exe = saved if saved and saved.is_file() else preferred
        if native and not vpxsetup.native_player_supported(exe):
            raise ValueError("Choose VPX 10.9 BGFX x64 build 7092 or later in the 10.9 family.")
        if not exe:
            raise ValueError(f"That folder has no {vpxsetup.vpx_exe_names()}. "
                             "Choose the folder Visual Pinball X is installed in.")
        self.settings["vpx_dir"] = str(folder)
        self.settings["vpx_exe"] = str(exe)
        self.save()

    def check_wsl(self):
        pending = self.settings.get("restart_boot")
        if pending:
            if pending == boot_session():
                return Check("Restart required", "Restart Windows, then reopen SPIKE 2 VPX.")
            self.settings.pop("restart_boot")
            self.save()
        missing = Check("Missing", "Select Set up and approve the Windows administrator prompt. "
                        "The app installs WSL 2 without adding Ubuntu.", "install_wsl")
        try:
            out = run(["wsl.exe", "--status"])
        except FileNotFoundError:
            return missing
        detail = runtime._why(out)
        status = detail.casefold()
        if needs_virtualization(detail):
            return Check("Needs attention", VIRTUALIZATION_GUIDANCE, "install_wsl")
        if out.returncode == 0 and not any(message in status for message in (
            "--install", "virtual machine platform", "wsl_e_wsl_optional_component_required",
        )):
            return Check("Ready", "Windows reports WSL available. The runtime check verifies WSL 2 can start.")
        if "e_accessdenied" in status:
            raise RuntimeError(detail)
        self.log.info("WSL status: %s", detail)
        return missing

    def check_wslg(self, linux):
        out = run(["wsl.exe", "--version"])
        match = re.search(r"(?im)^[^:：\r\n]*(?<![a-z0-9_])WSLg(?![a-z0-9_])"
                          r"[^:：\r\n]*[:：][^\S\r\n]*(\d+\.\d+(?:\.\d+)*)",
                          runtime._text(out.stdout).lstrip("\ufeff"))
        if out.returncode != 0 or not match:
            return Check("Missing", "Set up updates WSL to add Linux display and audio support.", "update_wsl")
        if linux.state == "Ready":
            return self.check_wslg_session()
        return Check("Detected", f"WSLg {match[1]} is installed. Install the runtime to check its session.")

    def wsl(self, *command, timeout=60):
        return run(["wsl.exe", "-d", DISTRO, "-e", *command], timeout=timeout)

    def arm_execution(self, linux_rig, mode):
        return run(["wsl.exe", "-d", DISTRO, "-u", "root", "-e", "bash",
                    linux_rig + "/vpx_arm_exec.sh", mode], timeout=30)

    def check_runtime(self):
        registered = distro_registration()
        if registered is None:
            return Check("Missing", "Set up downloads and imports this app’s SPIKE 2 Linux runtime.",
                         "install_runtime")
        base, version = registered
        if not self.owns_runtime(base):
            return Check("Needs attention", f"Another WSL distribution uses {DISTRO}. "
                         "Resolve the name conflict, then check again.")
        if version != 2:
            return Check("Repair needed", f"{DISTRO} is registered as WSL 1. "
                         "Back up its data, then select Convert runtime to convert it to WSL 2.",
                         "convert_runtime")
        manifest = self.wsl("cat", "/etc/pad-runtime.json")
        if manifest.returncode:
            detail = runtime._why(manifest)
            disk = base / "ext4.vhdx"
            if missing_runtime_mount(detail, disk):
                self.log.info("Runtime disk mount failed. %s", detail)
                if empty_runtime_folder(base):
                    return Check("Repair needed", f"WSL cannot find the runtime disk at {disk}. "
                                 "Restore it from backup if available, or click to reinstall the runtime.",
                                 REINSTALL_RUNTIME, disk)
                return Check("Needs attention", f"WSL cannot open the runtime disk at {disk}. "
                             "Check the drive connection, folder contents, and permissions, then check again.")
            raise RuntimeError(detail)
        image = json.loads(runtime._text(manifest.stdout))
        if (not isinstance(image, dict) or image.get("variant") != "full"
                or image.get("runtime_version") != runtime.RUNTIME_VERSION):
            return Check("Needs attention", f"{DISTRO} needs the full runtime version "
                         f"{runtime.RUNTIME_VERSION}. Back up its data before replacing it.")
        rig = self.wsl("wslpath", "-a", "-u", str(RIG))
        if rig.returncode:
            raise RuntimeError(runtime._why(rig))
        linux_rig = runtime._text(rig.stdout).strip()
        probe = self.wsl("bash", "-ec",
                         'for tool in arm-linux-gnueabihf-gcc gcc '
                         'debugfs fuse2fs fusermount3 ffmpeg python3; do '
                         'command -v "$tool" >/dev/null || { echo "Missing $tool"; exit 1; }; done; '
                         'for file in hwshim.c rootfs.sh playaudio.sh lcdring.py padlink.py padpath.sh; do '
                         'test -r "$1/$file" || { echo "Cannot read $file"; exit 1; }; done; '
                         'python3 -B -c \'import runpy,sys; runpy.run_path(sys.argv[1])\' "$1/padlink.py"',
                         "setup", linux_rig)
        if probe.returncode:
            raise RuntimeError(runtime._why(probe))
        arm = self.arm_execution(linux_rig, "check")
        if arm.returncode == 10:
            self.log.info("Restoring ARM execution for %s: %s", DISTRO, runtime._why(arm))
            arm = self.arm_execution(linux_rig, "repair")
            if arm.returncode:
                return Check("Repair needed", f"WSL could not restore ARM execution. {runtime._why(arm)}",
                             "repair_arm")
        if arm.returncode:
            raise RuntimeError(runtime._why(arm))
        return Check("Ready", f"{DISTRO} · runtime {runtime.RUNTIME_VERSION} · ARM execution verified in a chroot.")

    def repair_arm(self):
        registered = distro_registration()
        if registered is None or not self.owns_runtime(registered[0]) or registered[1] != 2:
            raise RuntimeError("ARM repair requires this app's SPIKE 2 WSL 2 distribution.")
        rig = self.wsl("wslpath", "-a", "-u", str(RIG))
        if rig.returncode:
            raise RuntimeError(runtime._why(rig))
        out = self.arm_execution(runtime._text(rig.stdout).strip(), "repair")
        if out.returncode:
            raise RuntimeError(runtime._why(out))

    def convert_runtime(self):
        registered = distro_registration()
        if registered is None or not self.owns_runtime(registered[0]) or registered[1] != 1:
            raise RuntimeError("Conversion requires this app's SPIKE 2 WSL 1 distribution.")
        out = run(["wsl.exe", "--set-version", DISTRO, "2"], timeout=1800)
        if out.returncode:
            raise RuntimeError(runtime._why(out))

    def check_wslg_session(self):
        out = self.wsl("sh", "-c", WSLG_SESSION, "sh", str(WSLG_WAIT), WSLG_X11, timeout=WSLG_WAIT + 60)
        if out.returncode:
            parts = ("display", "audio")
            missing = [p for p in runtime._text(out.stdout).split() if p in parts] or list(parts)
            return Check("Needs attention", f"The runtime cannot see the WSLg {' or '.join(missing)}. "
                         "Run wsl --shutdown and check again. If it still fails, make sure GUI "
                         "applications are enabled in WSL settings.")
        return Check("Ready", "The SPIKE 2 runtime can see the WSLg display and audio sockets.")

    def vpx_folder(self):
        """Use the chosen folder or the folder of a legacy saved executable."""
        saved = self.settings.get("vpx_dir")
        legacy = self.settings.get("vpx_exe")
        if isinstance(saved, str) and saved:
            return Path(saved)
        elif isinstance(legacy, str) and legacy:
            return Path(legacy).parent
        return VPX_DEFAULT_DIR if vpxsetup.vpx_exe_for(str(VPX_DEFAULT_DIR)) else None

    def _saved_vpx_executable(self, folder):
        saved = self.settings.get("vpx_exe")
        if isinstance(saved, str) and vpxsetup.vpx_player(saved):
            path = Path(saved)
            if path.parent == folder:
                return path
        return None

    def vpx_choices(self):
        folder = self.vpx_folder()
        if folder is None:
            return []
        if native_session.configured_runtime():
            bgfx = folder / vpxsetup.VPX_BGFX
            return [bgfx] if bgfx.is_file() else []
        return [folder / player["name"] for player in vpxsetup.VPX_EXES
                if (folder / player["name"]).is_file()]

    def vpx_executable(self, vr=False):
        """Use the saved desktop executable and keep VR in the same version."""
        folder = self.vpx_folder()
        if not folder:
            return None
        exe = self._saved_vpx_executable(folder) or vpxsetup.vpx_exe_for(str(folder))
        if not exe:
            return None
        if not vr:
            return Path(exe)
        if not Path(exe).is_file():
            return None
        if vpxsetup.vpx_is_bgfx(exe):
            return Path(exe) if self.native_lcd_selected() else None
        legacy = vpxsetup.legacy_vr_exe(exe)
        return Path(legacy) if legacy else None

    def check_native_runtime(self):
        folder = native_session.configured_runtime()
        required = (
            "unspike.exe", "libEGL.dll", "libGLESv2.dll", "runtime/guest/lib/hwshim.so",
            "runtime/guest/gl/libEGL.so.1", "runtime/guest/gl/libGLESv2.so.2",
        )
        missing = next((filename for filename in required if not (folder / filename).is_file()), None)
        if missing:
            return Check("Missing", f"The native engine folder is missing {missing}. Repair the native runtime.")
        manifest_path = folder / "manifest.json"
        if not manifest_path.is_file():
            return Check("Repair needed", "The native engine manifest is missing.")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
            return Check("Repair needed", "The native engine manifest is invalid.")
        if manifest.get("unspike") != "5593939cc09480655f437fb255fef1cc3a5e1734":
            return Check("Needs attention", "The native engine manifest does not match this release.")
        for name, digest in manifest["files"].items():
            file = (folder / name).resolve()
            if (not file.is_relative_to(folder) or not file.is_file()
                    or payloads.file_sha256(file) != digest):
                return Check("Repair needed", f"The native engine failed verification for {name}.")
        if not set(required) <= manifest["files"].keys():
            return Check("Repair needed", "The native engine manifest is incomplete.")
        return Check("Ready", f"Verified the Windows x64 runtime at {folder}.")

    def check_vpx(self):
        # Kept for the UI, which shows it without the file and registry reads behind it.
        exe = self.vpx_executable()
        native = native_session.configured_runtime()
        if native and not vpxsetup.native_player_supported(exe):
            state = "Needs attention" if exe else "Missing"
            return Check(state, "Choose VPX 10.9 BGFX x64 build 7092 or later in the 10.9 family.")
        native_status = ""
        if vpxsetup.vpx_is_bgfx(exe):
            try:
                vpxsetup.install_native_lcd(exe)
                minimum = vpxsetup.dotted(vpxsetup.NATIVE_LCD_MIN_BUILD)
                native_status = ("Native LCD ready" if self.native_lcd_available()
                                 else f"Bundled LCD plugin requires VPX {minimum} or newer")
            except OSError as exc:
                self.log.warning("Could not install the SPIKE 2 LCD plugin: %s", exc)
                native_status = "Native LCD setup unavailable. See the setup log."
        if native and not vpxsetup.native_lcd_installed(exe):
            return Check("Repair needed", "The SPIKE 2 LCD plugin is missing. Repair this installation.")
        self.vr = self.vr_status()
        if exe is None or not exe.is_file():
            if exe is not None:
                return Check("Missing", f"{exe.name} is missing. Select an installed VPX version in Setup.")
            return Check("Missing", "Choose your Visual Pinball X folder. "
                         "If needed, install version 10.8 or newer (Windows x64) first.")
        version = vpxsetup.vpx_version(exe)
        if version is None:
            return Check("Needs attention", f"Windows could not read the version of {exe.name}. "
                         "Choose a folder with a compatible Visual Pinball X.")
        if version < vpxsetup.VPX_MIN:
            return Check("Needs attention", f"VPX {vpxsetup.dotted(version)} detected. "
                         f"Install version {vpxsetup.dotted(vpxsetup.VPX_MIN)} or newer.")
        runtime, why = self.vr
        return Check("Ready", f"VPX {vpxsetup.dotted(version)} · {exe.parent} · "
                     + (f"VR ready ({runtime})" if runtime else f"VR unavailable. {why}")
                     + (f" · {native_status}" if native_status else ""))

    def vr_status(self):
        """("<what drives the headset>", "") when VR can be played, else ("",
        why not)."""
        exe = self.vpx_executable(vr=True)
        selected = self.vpx_executable()
        if vpxsetup.vpx_is_bgfx(selected):
            exe = selected
            if not vpxsetup.native_lcd_build_supported(exe):
                minimum = vpxsetup.dotted(vpxsetup.NATIVE_LCD_MIN_BUILD)
                return "", f"The native LCD plugin requires VPX {minimum} or newer."
            if not vpxsetup.native_lcd_installed(exe):
                return "", "Install the SPIKE 2 LCD plugin for VPX 10.9."
            if not self.native_lcd_selected():
                return "", "Enable Native Stern LCD in Cabinet Setup to use 10.9 OpenXR."
            runtime = vpxsetup.openxr_runtime()
            return (runtime, "") if runtime else ("", "Select an active OpenXR runtime for your headset.")
        if exe is None:
            return "", "The selected VPX version needs a matching 10.8 OpenGL player (VPinballX_GL64.exe)."
        return vpxsetup.vr_runtime(str(exe.parent))

    def vr_wanted(self):
        return self.settings.get("vr") is True

    def set_vr(self, on):
        self.settings["vr"] = bool(on)
        self.save()

    def native_lcd_available(self):
        exe = self.vpx_executable()
        return (vpxsetup.native_lcd_installed(exe)
                and vpxsetup.native_lcd_build_supported(exe))

    def native_lcd_selected(self):
        return (bool(native_session.configured_runtime()) or self.settings.get("native_lcd") is not False
                ) and self.native_lcd_available()

    def native_lcd_wanted(self):
        if self.vr_wanted():
            return vpxsetup.vpx_is_bgfx(self.vpx_executable(vr=True))
        return self.native_lcd_selected()

    def set_native_lcd(self, on):
        self.settings["native_lcd"] = bool(on)
        self.save()

    def check_controller(self):
        return self.controller("check")

    def controller(self, action):
        exe = Path(sys.executable).with_name("python.exe")
        if not exe.is_file():
            exe = Path(sys.executable)
        args = [str(KIT / "standalone_controller.py"), action]
        if action == "register":
            if native_session.configured_runtime():
                out = run([str(exe), *args, str(self.controller_log), "--per-user"], timeout=30)
            else:
                out = elevated(exe, [*args, str(self.controller_log)], timeout=300)
            if out.returncode:
                raise RuntimeError(f"Controller registration failed or elevation was declined. "
                                   f"Details in {self.controller_log}.")
            return
        out = run([str(exe), *args], timeout=30)
        if out.returncode:
            raise RuntimeError(runtime._why(out))
        state, detail = json.loads(out.stdout)
        return Check(state, detail, "register_controller" if state in ("Missing", "Repair needed") else "")

    def probe(self, name, fn):
        try:
            check = fn()
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
            self.log.exception("%s check failed", ROWS[name])
            detail = str(exc)
            if name == "runtime" and needs_virtualization(detail):
                check = Check("Needs attention", VIRTUALIZATION_GUIDANCE)
            else:
                check = Check("Check failed", f"{detail} See the setup log and check again.")
        self.log.info("%s — %s: %s", ROWS[name], check.state, check.detail)
        failure = self.settings.get("failure")
        if isinstance(failure, dict) and failure.get("row") == name and failure.get("detail"):
            if check.state in ("Ready", "Detected", "Restart required"):
                self.settings.pop("failure")
                self.save()
            else:
                return Check("Setup failed", f"{failure['detail']} {check.detail} See the setup log.",
                             check.action, check.missing_disk)
        return check

    def checks(self):
        if sys.platform != "win32" or sys.getwindowsversion().build < 19044:
            return {key: Check("Unavailable", "Requires Windows 11 or Windows 10 build 19044 or newer.")
                    for key in ROWS}
        if native_session.configured_runtime():
            return {
                "wsl": Check("Ready", "Windows-native runtime selected."),
                "wslg": Check("Ready", "Windows provides display and audio."),
                "runtime": self.probe("runtime", self.check_native_runtime),
                "vpx": self.probe("vpx", self.check_vpx),
                "controller": self.probe("controller", self.check_controller),
            }
        wsl = self.probe("wsl", self.check_wsl)
        if wsl.state == "Ready":
            linux = self.probe("runtime", self.check_runtime)
            wslg = self.probe("wslg", lambda: self.check_wslg(linux))
            if linux.state == "Ready":
                wsl = Check("Ready", f"WSL 2 started the {DISTRO} distribution.")
        else:
            wslg = linux = Check("Waiting", "Complete WSL 2 setup first.")
        return {"wsl": wsl, "wslg": wslg, "runtime": linux,
                "vpx": self.probe("vpx", self.check_vpx),
                "controller": self.probe("controller", self.check_controller)}

    def install_platform(self, mode):
        boot = boot_session()
        out = elevated("powershell.exe",
                       ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-File", APP / "installer" / "setup_spike2_wsl.ps1",
                        "-Mode", mode, "-Log", self.platform_log], timeout=900)
        if out.returncode == 3010:
            self.settings["restart_boot"] = boot
            self.save()
        elif out.returncode:
            self.log.error("Elevated WSL command: %s. Platform log: %s",
                           runtime._why(out), self.platform_log)
            raise RuntimeError("WSL setup failed or administrator permission was declined.")

    def install_runtime(self, progress=None):
        if distro_registration() is not None:
            raise RuntimeError(f"{DISTRO} already exists. Check its status before attempting another import.")
        target = self.runtime_install_target()
        archive = self.runtime_archive(progress)
        self.import_runtime(target, archive, progress)

    def runtime_install_target(self):
        target = self.runtime_dir.resolve()
        if not empty_runtime_folder(target):
            raise RuntimeError(f"The runtime needs an empty folder on an available drive. Check {target} "
                               "or run the installer again to choose another location.")
        return target

    def runtime_archive(self, progress):
        image = runtime.IMAGE
        stamp = image.sha256[:12]
        cache = self.data / "downloads" / f"{stamp}-{image.filename}"
        cache.parent.mkdir(parents=True, exist_ok=True)
        if progress:
            progress("Checking for a verified SPIKE 2 runtime download…")
        if not payloads.verify(str(cache), image)[0]:
            runtime._need_room(str(cache.parent), image.size + runtime.DOWNLOAD_SLACK,
                               "download the SPIKE 2 runtime")
            if progress:
                progress("Downloading the SPIKE 2 runtime…", 0, image.size)
            payloads.download(image, str(cache), log=self.log.info,
                              progress=(lambda done, total: progress("Downloading the SPIKE 2 runtime…", done, total))
                              if progress else None,
                              verifying=(lambda: progress("Verifying the runtime download…")) if progress else None)
        return cache

    def import_runtime(self, target, archive, progress):
        if progress:
            progress("Installing the SPIKE 2 runtime in WSL…")
        runtime.import_image(DISTRO, str(target), str(archive))
        self.settings["runtime_dir"] = str(target)
        self.save()

    def reinstall_runtime(self, missing_disk, progress):
        target = self.runtime_install_target()
        check = self.check_runtime()
        if check.action != REINSTALL_RUNTIME or check.missing_disk != missing_disk:
            raise RuntimeError("The runtime status changed. Check again before reinstalling.")
        archive = self.runtime_archive(progress)
        if self.runtime_install_target() != target:
            raise RuntimeError("The runtime installation folder changed. Check again before reinstalling.")
        runtime._need_room(str(Path(target.anchor)), runtime.IMPORT_ROOM, "install the SPIKE 2 runtime")
        if (distro_registration() != (missing_disk.parent, 2)
                or not empty_runtime_folder(missing_disk.parent)):
            raise RuntimeError("The runtime status changed. Check again before reinstalling.")
        if progress:
            progress("Removing the stale SPIKE 2 WSL registration…")
        self.log.info("Unregistering %s with missing disk %s", DISTRO, missing_disk)
        out = run(["wsl.exe", "--unregister", DISTRO], timeout=120)
        if out.returncode:
            raise RuntimeError(f"WSL could not remove the stale runtime registration. {runtime._why(out)}")
        if distro_registration() is not None:
            raise RuntimeError(f"{DISTRO} is still registered. Check its status before importing the runtime.")
        self.import_runtime(target, archive, progress)

    def repair(self, key, action, *, progress=None, missing_disk=None):
        steps = {"install_wsl": lambda: self.install_platform("Install"),
                 "update_wsl": lambda: self.install_platform("Update"),
                 "install_runtime": lambda: self.install_runtime(progress),
                 REINSTALL_RUNTIME: lambda: self.reinstall_runtime(missing_disk, progress),
                 "convert_runtime": self.convert_runtime,
                 "repair_arm": self.repair_arm,
                 "register_controller": lambda: self.controller("register")}
        self.settings.pop("failure", None)
        self.save()
        self.log.info("Setting up %s", ROWS[key])
        try:
            if progress:
                message = f"Setting up {ROWS[key]}…"
                if action in ("install_wsl", "update_wsl", "register_controller") and not native_session.configured_runtime():
                    message += " Check for a Windows administrator prompt."
                progress(message)
            steps[action]()
            if progress:
                progress("Checking the installation…")
            checks = self.checks()
            if checks[key].state in ("Ready", "Detected", "Restart required"):
                return checks
            if key == "wslg" and "restart_boot" in self.settings:
                return checks
            raise RuntimeError(f"{ROWS[key]} did not pass its check after setup.")
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
            self.log.exception("%s setup failed", ROWS[key])
            detail = str(exc)
            if key == "runtime" and needs_virtualization(detail):
                detail = VIRTUALIZATION_GUIDANCE
            self.settings["failure"] = {"row": key, "detail": detail}
            self.save()
            if progress:
                progress("Checking what needs attention…")
            return self.checks()
