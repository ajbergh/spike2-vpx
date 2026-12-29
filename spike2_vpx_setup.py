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

from spike2_vpx import dof_migration, standalone, vpmu_install, vpx

APP = Path(__file__).resolve().parent
VPX_DEFAULT_DIR = Path(r"C:\vPinball\VisualPinball")
# Earlier releases looked only for this misspelling.
VPX_LEGACY_DIR = Path(r"C:\vPinball\VisualPinbal")
MIN_WINDOWS_BUILD = 17763  # Windows 10 version 1809 (LTSC 2019)
REQUIRED_ROWS = ("vpx", "vpmu", "roms")
ROWS = {
    "vpx": "Visual Pinball X",
    "vpmu": "VPMU plugin",
    "roms": "ROM folder",
    "dof": "DirectOutput (DOF)",
}


@dataclass(frozen=True)
class Check:
    state: str
    detail: str
    action: str = ""


def _game_pairing(row):
    if not isinstance(row, dict):
        return None
    pairing = row.get("title"), row.get("image"), row.get("vpmu_table", "")
    if all(isinstance(value, str) for value in pairing):
        return pairing
    return None


class Setup:
    def __init__(self, data=None, *, log_to_file=True):
        self.data = Path(data or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Spike2Vpx")
        self.log_path = self.data / "logs" / "setup.log"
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
        if chosen.is_file() and vpx.vpx_is_bgfx(chosen):
            folder, exe = chosen.parent, chosen
        else:
            folder = chosen.parent if chosen.is_file() else chosen
            exe = vpx.vpx_exe_for(folder)
        if not exe or not vpx.native_player_supported(exe):
            raise ValueError(f"Choose {vpx.PLAYER_REQUIREMENT}.")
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
        return next((folder for folder in (VPX_DEFAULT_DIR, VPX_LEGACY_DIR)
                     if vpx.vpx_exe_for(folder)), None)

    def vpx_choices(self):
        return vpx.native_players(self.vpx_folder())

    def vpx_executable(self):
        """Return the configured player, preserving the explicit selection."""
        folder = self.vpx_folder()
        if not folder:
            return None
        saved = self.settings.get("vpx_exe")
        if isinstance(saved, str) and vpx.vpx_is_bgfx(saved) and Path(saved).parent == folder:
            exe = Path(saved)
        else:
            exe = vpx.vpx_exe_for(folder)
        return exe if exe and exe.is_file() else None

    def check_vpx(self):
        # Kept for the UI, which shows it without the file and registry reads behind it.
        exe = self.vpx_executable()
        if exe is None:
            self.vr = "", "Choose VPX 10.9 BGFX x64 in Setup."
            return Check("Missing", f"Choose {vpx.PLAYER_REQUIREMENT}.")
        if not vpx.native_player_supported(exe):
            self.vr = "", "Choose VPX 10.9 BGFX x64 (build 7092+) for VR."
            return Check("Needs attention", f"Choose {vpx.PLAYER_REQUIREMENT}.")
        self.vr = self.vr_status()
        runtime, why = self.vr
        version = vpx.dotted(vpx.vpx_file_version(exe))
        return Check("Ready", f"VPX {version} · {exe.parent} · "
                     + (f"VR ready ({runtime})" if runtime else f"VR unavailable. {why}"))

    def check_vpmu(self):
        exe = self.vpx_executable()
        if exe is None or not vpx.native_player_supported(exe):
            return Check("Waiting", "Choose Visual Pinball X first.")
        plugin = standalone.plugins(exe, self.dof_arguments()).get("vpmu")
        if not plugin or not plugin.available:
            if vpmu_install.LOCAL_SPIKE3_LOCK:
                return Check("Missing", "Copy the locally built Spike 3 VPMU plugin into this player's plugins\\vpmu folder.")
            return Check("Missing", "Games run on the VPMU plugin. Install it for this player.")
        return Check("Ready", f"VPMU {plugin.version}")

    def check_roms(self):
        """The folder imports put ROM sets in, read as an import reads it."""
        from spike2_vpx.player import Player
        if self.vpx_executable() is None:
            return Check("Waiting", "Choose Visual Pinball X first.")
        try:
            home = Player(self).import_home()
        except ValueError:
            return Check("Missing", "In VPX, open the PinMAME plugin settings and set PinMAME Folder to your "
                                    "VPinMAME folder. Save, close VPX, then click Check again.")
        return Check("Ready", str(home / "roms"))

    def vr_status(self):
        """("<what drives the headset>", "") when VR can be played, else ("", why not)."""
        runtime = vpx.openxr_runtime()
        return (runtime, "") if runtime else ("", "Select an active OpenXR runtime for your headset.")

    def vr_wanted(self):
        return self.settings.get("vr") is True

    def set_vr(self, on):
        self.settings["vr"] = bool(on)
        self.save()

    def set_dof_legacy_source(self, path):
        clean = str(path or "").strip()
        if clean:
            self.settings["dof_legacy_source"] = clean
        else:
            self.settings.pop("dof_legacy_source", None)
        self.save()

    def dof_arguments(self):
        """The VPX arguments a launch would use, so DOF is read from the same folders."""
        arguments = self.settings.get("vpx_arguments", "")
        arguments = arguments if isinstance(arguments, str) else ""
        exe = self.vpx_executable()
        return standalone.arguments(self.data, Path(exe), arguments) if exe else arguments

    def check_dof(self):
        assessment = dof_migration.assess_dof_setup(
            self.settings,
            vpx_exe=self.vpx_executable(),
            vpx_arguments=self.dof_arguments(),
        )
        self.dof_assessment = assessment
        return Check(assessment.state, assessment.detail, assessment.action)

    def probe(self, name, fn):
        try:
            check = fn()
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
            self.log.exception("%s check failed", ROWS[name])
            check = Check("Check failed", f"{exc} See the setup log and check again.")
        self.log.info("%s — %s: %s", ROWS[name], check.state, check.detail)
        return check

    def checks(self):
        """Check every row."""
        if sys.platform != "win32" or sys.getwindowsversion().build < MIN_WINDOWS_BUILD:
            message = f"Requires Windows 10 version 1809 (build {MIN_WINDOWS_BUILD}) or later, x64."
            return {key: Check("Unavailable", message) for key in ROWS}
        return {
            "vpx": self.probe("vpx", self.check_vpx),
            "vpmu": self.probe("vpmu", self.check_vpmu),
            "roms": self.probe("roms", self.check_roms),
            "dof": self.probe("dof", self.check_dof),
        }
