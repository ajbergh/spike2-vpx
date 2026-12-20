"""Setup checks and actions for the standalone Windows player."""

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import json
import logging
import os
import subprocess
import sys
from tempfile import NamedTemporaryFile
from time import sleep

from spike2_vpx import dof_migration, payloads

APP = Path(__file__).resolve().parent
RIG = APP / "tools" / "spike2_emu"
KIT = RIG / "vpx"
sys.path.insert(0, str(KIT))
import native_session  # noqa: E402
import padlaunch  # noqa: E402
import vpxsetup  # noqa: E402

VPX_DEFAULT_DIR = Path(r"C:\vPinball\VisualPinbal")
VPX_NATIVE_RELEASES = "https://github.com/vpinball/vpinball/releases"
MIN_WINDOWS_BUILD = 17763  # Windows 10 version 1809 (LTSC 2019)
REQUIRED_ROWS = ("runtime", "vpx", "controller")
ROWS = {
    "runtime": "SPIKE 2 runtime",
    "vpx": "Visual Pinball X",
    "controller": "Table controller",
    "dof": "DirectOutput (DOF)",
}


@dataclass(frozen=True)
class Check:
    state: str
    detail: str
    action: str = ""
    controller_install: str = ""


def run(command, timeout=30):
    return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          timeout=timeout)


def _error_text(out):
    for stream in (getattr(out, "stderr", b""), getattr(out, "stdout", b"")):
        text = " ".join((stream or b"").decode("utf-8", "replace").split())
        if text:
            return text
    return f"exit {getattr(out, 'returncode', '?')}"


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
        self.dof_assessment = None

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
        self.data.mkdir(parents=True, exist_ok=True)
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
            # A Windows reader can briefly hold setup.json without delete
            # sharing. Retry the same atomic replacement under the writer lock.
            for delay in (0.01, 0.025, 0.05, 0.1):
                try:
                    temporary.replace(self.settings_path)
                except PermissionError as exc:
                    if getattr(exc, "winerror", None) not in (5, 32):
                        raise
                    sleep(delay)
                else:
                    return
            temporary.replace(self.settings_path)
        finally:
            temporary.unlink(missing_ok=True)

    def choose_vpx(self, path):
        """Save the chosen VPX executable or find it inside a chosen folder.
        Any non-player file stands for the folder it is in."""
        chosen = Path(path).resolve()
        if chosen.is_file() and (vpxsetup.vpx_player(chosen)
                                or (chosen.name.casefold().startswith("vpinballx")
                                    and chosen.suffix.casefold() == ".exe")):
            folder, exe = chosen.parent, chosen
        else:
            folder = chosen.parent if chosen.is_file() else chosen
            exe = self._folder_vpx_executable(folder)
        if not exe:
            raise ValueError(f"That folder has no supported Visual Pinball X player. "
                             f"Choose {vpxsetup.NATIVE_PLAYER_REQUIREMENT}.")
        if not self._supported_vpx(exe):
            raise ValueError(f"Choose {vpxsetup.NATIVE_PLAYER_REQUIREMENT}.")
        previous = self.vpx_executable()
        if vpxsetup.vpx_is_bgfx(previous) and not vpxsetup.vpx_is_bgfx(exe):
            self.settings["dof_bgfx_exe"] = str(previous)
            self.settings["dof_bgfx_arguments"] = self.settings.get("vpx_arguments", "")
        self.settings["vpx_dir"] = str(folder)
        self.settings["vpx_exe"] = str(exe)
        self.save()

    def vpx_folder(self):
        """Use the chosen folder or the folder of a saved executable."""
        saved = self.settings.get("vpx_dir")
        legacy = self.settings.get("vpx_exe")
        if isinstance(saved, str) and saved:
            return Path(saved)
        if isinstance(legacy, str) and legacy:
            return Path(legacy).parent
        return VPX_DEFAULT_DIR if vpxsetup.vpx_exe_for(VPX_DEFAULT_DIR) else None

    def _saved_vpx_executable(self, folder):
        saved = self.settings.get("vpx_exe")
        if isinstance(saved, str) and vpxsetup.vpx_player(saved):
            path = Path(saved)
            if path.parent == folder:
                return path
        return None

    @staticmethod
    def _supported_vpx(exe):
        return vpxsetup.native_player_supported(exe) or vpxsetup.legacy_native_player_supported(exe)

    def vpx_choices(self):
        return vpxsetup.native_players(self.vpx_folder())

    def _folder_vpx_executable(self, folder):
        choices = vpxsetup.native_players(folder)
        if choices:
            return choices[0]
        found = vpxsetup.vpx_exe_for(folder)
        return Path(found) if found else None

    def vpx_executable(self, vr=False):
        """Return the configured player, preserving the explicit selection."""
        folder = self.vpx_folder()
        if not folder:
            return None
        exe = self._saved_vpx_executable(folder) or self._folder_vpx_executable(folder)
        if not exe or not exe.is_file():
            return None
        if vr and not self.native_lcd_selected():
            return vpxsetup.legacy_vr_exe(exe)
        return exe

    def check_native_runtime(self):
        folder = native_session.configured_runtime()
        if folder is None:
            return Check("Missing", "The Windows-native SPIKE 2 runtime was not found. "
                         "Install SPIKE 2 VPX or configure native-engine.")
        folder = folder.resolve()
        required = (
            "s2v-engine.exe", "libEGL.dll", "libGLESv2.dll", "runtime/guest/lib/hwshim.so",
            "runtime/guest/gl/libEGL.so.1", "runtime/guest/gl/libGLESv2.so.2",
        )
        missing = next((filename for filename in required if not (folder / filename).is_file()), None)
        if missing:
            self.log.warning("Missing native runtime file: %s", folder / missing)
            return Check("Missing", "The SPIKE 2 VPX runtime is incomplete. Repair the installation.")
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
                self.log.warning("Native runtime verification failed for: %s", name)
                return Check("Repair needed", "The SPIKE 2 VPX runtime failed verification. Repair the installation.")
        if not set(required) <= manifest["files"].keys():
            return Check("Repair needed", "The native engine manifest is incomplete.")
        return Check("Ready", f"Verified the Windows x64 runtime at {folder}.")

    def check_vpx(self):
        # Kept for the UI, which shows it without the file and registry reads behind it.
        exe = self.vpx_executable()
        if exe is None:
            self.vr = "", "Choose VPX 10.9 BGFX x64 in Setup."
            return Check("Missing", f"Choose {vpxsetup.NATIVE_PLAYER_REQUIREMENT}.")
        if vpxsetup.legacy_native_player_supported(exe):
            self.vr = self.vr_status()
            version = vpxsetup.dotted(vpxsetup.vpx_file_version(exe))
            advice = vpxsetup.renderer_advice(exe)
            runtime, why = self.vr
            return Check("Ready", f"VPX {version} · {exe.parent} · Separate Stern LCD window · "
                         + (f"VR ready ({runtime})" if runtime else f"VR unavailable. {why}")
                         + (f". {advice}" if advice else ""))
        if not vpxsetup.native_player_supported(exe):
            self.vr = "", "Choose VPX 10.9 BGFX x64 (build 7092+) for VR."
            return Check("Needs attention", f"Choose {vpxsetup.NATIVE_PLAYER_REQUIREMENT}.")
        native_status = ""
        try:
            vpxsetup.install_native_lcd(exe)
            minimum = vpxsetup.dotted(vpxsetup.NATIVE_LCD_MIN_BUILD)
            native_status = ("Native LCD ready" if self.native_lcd_available()
                             else f"Bundled LCD plugin requires VPX {minimum} or newer")
        except OSError as exc:
            self.log.warning("Could not install the SPIKE 2 LCD plugin: %s", exc)
            native_status = "Native LCD setup unavailable. See the setup log."
        if not vpxsetup.native_lcd_installed(exe):
            self.vr = "", "Install the SPIKE 2 LCD plugin for VPX 10.9."
            return Check("Repair needed", "The SPIKE 2 LCD plugin is missing. Repair this installation.")
        version = vpxsetup.vpx_version(exe)
        if version is None:
            self.vr = "", "Choose VPX 10.9 BGFX x64 in Setup."
            return Check("Needs attention", f"Windows could not read the version of {exe.name}. "
                         "Choose a folder with a compatible Visual Pinball X 10.9 BGFX.")
        self.vr = self.vr_status()
        runtime, why = self.vr
        return Check("Ready", f"VPX {vpxsetup.dotted(version)} · {exe.parent} · "
                     + (f"VR ready ({runtime})" if runtime else f"VR unavailable. {why}")
                     + (f" · {native_status}" if native_status else ""))

    def vr_status(self):
        """("<what drives the headset>", "") when VR can be played, else ("", why not)."""
        exe = self.vpx_executable()
        if not vpxsetup.vpx_is_bgfx(exe):
            gl = vpxsetup.legacy_vr_exe(exe)
            if not gl:
                return "", "Install VPX 10.8 OpenGL x64 (VPinballX_GL64.exe) or choose VPX 10.9 BGFX."
            return vpxsetup.legacy_vr_runtime(gl.parent)
        if not vpxsetup.native_lcd_build_supported(exe):
            minimum = vpxsetup.dotted(vpxsetup.NATIVE_LCD_MIN_BUILD)
            return "", f"The native LCD plugin requires VPX {minimum} or newer."
        if not vpxsetup.native_lcd_installed(exe):
            return "", "Install the SPIKE 2 LCD plugin for VPX 10.9."
        runtime = vpxsetup.openxr_runtime()
        return (runtime, "") if runtime else ("", "Select an active OpenXR runtime for your headset.")

    def vr_wanted(self):
        return self.settings.get("vr") is True

    def legacy_vpx_selected(self):
        return vpxsetup.legacy_native_player_supported(self.vpx_executable())

    def set_vr(self, on):
        self.settings["vr"] = bool(on)
        self.save()

    def hardware_video_enabled(self):
        return self.settings.get("hardware_video") is not False

    def set_hardware_video(self, on):
        self.settings["hardware_video"] = bool(on)
        self.save()

    def perf_log_enabled(self):
        return self.settings.get("perf_log") is True

    def set_perf_log(self, on):
        self.settings["perf_log"] = bool(on)
        self.save()

    def native_lcd_available(self):
        exe = self.vpx_executable()
        return (vpxsetup.vpx_is_bgfx(exe)
                and vpxsetup.native_lcd_installed(exe)
                and vpxsetup.native_lcd_build_supported(exe))

    def native_lcd_selected(self):
        return self.native_lcd_available()

    def native_lcd_wanted(self):
        return self.native_lcd_available()

    def set_native_lcd(self, on):
        self.settings["native_lcd"] = bool(on)
        self.save()

    def _update_local_kit(self, **updates):
        """Mirror DOF settings into this Setup instance's own vpx.json."""
        kit_path = self.data / "vpx.json"
        try:
            loaded = json.loads(kit_path.read_text(encoding="utf-8"))
            kit = loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            kit = {}
        kit.update(updates)
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            tmp = kit_path.with_name(kit_path.name + ".tmp")
            tmp.write_text(json.dumps(kit, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(kit_path)
        except OSError:
            pass

    def dof_backend(self):
        return dof_migration.normalize_backend(self.settings.get("dof_backend"))

    def set_dof_backend(self, backend):
        normalized = dof_migration.normalize_backend(backend)
        self.settings["dof_backend"] = normalized
        self.save()
        self._update_local_kit(dof_backend=normalized)
        return normalized

    def dof_legacy_source(self):
        saved = self.settings.get("dof_legacy_source")
        return saved.strip() if isinstance(saved, str) and saved.strip() else ""

    def set_dof_legacy_source(self, path):
        clean = str(path or "").strip()
        if clean:
            self.settings["dof_legacy_source"] = clean
        else:
            self.settings.pop("dof_legacy_source", None)
        self.save()

    def dof_allow_legacy_writes(self):
        return self.settings.get("dof_allow_legacy_writes") is True

    def set_dof_allow_legacy_writes(self, allowed):
        self.settings["dof_allow_legacy_writes"] = bool(allowed)
        self.save()
        self._update_local_kit(dof_allow_legacy_writes=bool(allowed))

    def check_dof(self):
        vpx_args = self.settings.get("vpx_arguments", "")
        assessment = dof_migration.assess_dof_setup(
            self.settings,
            vpx_exe=self.vpx_executable(),
            vpx_arguments=vpx_args if isinstance(vpx_args, str) else "",
        )
        self.dof_assessment = assessment
        return Check(assessment.state, assessment.detail, assessment.action)

    def check_controller(self):
        return self.controller("check")

    def controller(self, action, *, replacement=()):
        exe = Path(sys.executable).with_name("python.exe")
        if not exe.is_file():
            exe = Path(sys.executable)
        args = [str(KIT / "standalone_controller.py"), action]
        if action in ("register", "replace"):
            out = run([str(exe), *args, str(self.controller_log), *replacement, "--per-user"], timeout=30)
            if out.returncode:
                if action == "replace" and out.returncode == 2:
                    raise RuntimeError("The table controller registration changed. Select Check again and retry.")
                raise RuntimeError(f"Controller registration failed. Details in {self.controller_log}.")
            return
        out = run([str(exe), *args], timeout=30)
        if out.returncode:
            raise RuntimeError(_error_text(out))
        state, detail, *replacement_info = json.loads(out.stdout)
        if replacement_info:
            (mode, install), = replacement_info
            return Check(state, detail, f"{mode}_controller", install)
        return Check(state, detail, "register_controller" if state in ("Missing", "Repair needed") else "")

    def probe(self, name, fn):
        try:
            check = fn()
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
            self.log.exception("%s check failed", ROWS[name])
            check = Check("Check failed", f"{exc} See the setup log and check again.")
        self.log.info("%s — %s: %s", ROWS[name], check.state, check.detail)
        failure = self.settings.get("failure")
        if isinstance(failure, dict) and failure.get("row") == name and failure.get("detail"):
            if check.state == "Ready":
                self.settings.pop("failure")
                self.save()
            else:
                return Check("Setup failed", f"{failure['detail']} {check.detail} See the setup log.",
                             check.action, check.controller_install)
        return check

    def checks(self, *, verified_runtime=None):
        """Check every row.

        verified_runtime takes a Ready runtime check from earlier in this session.
        A DOF change cannot alter the runtime files, so the caller can skip hashing
        them again. Any other result runs the full runtime verification.
        """
        if sys.platform != "win32" or sys.getwindowsversion().build < MIN_WINDOWS_BUILD:
            message = f"Requires Windows 10 version 1809 (build {MIN_WINDOWS_BUILD}) or later, x64."
            return {key: Check("Unavailable", message) for key in ROWS}
        reuse = verified_runtime is not None and verified_runtime.state == "Ready"
        return {
            "runtime": verified_runtime if reuse else self.probe("runtime", self.check_native_runtime),
            "vpx": self.probe("vpx", self.check_vpx),
            "controller": self.probe("controller", self.check_controller),
            "dof": self.probe("dof", self.check_dof),
        }

    def repair(self, key, action, *, progress=None, controller_install=""):
        steps = {
            "register_controller": lambda: self.controller("register"),
            "repair_controller": lambda: self.controller("replace", replacement=("repair", controller_install)),
            "switch_controller": lambda: self.controller("replace", replacement=("switch", controller_install)),
        }
        self.settings.pop("failure", None)
        self.save()
        self.log.info("Setting up %s", ROWS[key])
        try:
            if progress:
                progress(f"Setting up {ROWS[key]}…")
            steps[action]()
            if progress:
                progress("Checking the installation…")
            checks = self.checks()
            if checks[key].state == "Ready":
                return checks
            raise RuntimeError(f"{ROWS[key]} did not pass its check after setup.")
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
            self.log.exception("%s setup failed", ROWS[key])
            self.settings["failure"] = {"row": key, "detail": str(exc)}
            self.save()
            if progress:
                progress("Checking what needs attention…")
            return self.checks()
