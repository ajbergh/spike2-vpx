"""Portable preferences and previewable support reports."""

from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import platform
import re
import sys
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile


PROFILES = ("Desktop", "Cabinet")
BACKUP_FORMAT = "spike2-vpx-library"


def atomic_write(path, content):
    """Replace ``path`` with ``content`` or leave it untouched.

    The bytes reach the disk before the rename, so a crash cannot leave a
    zero-length file under the final name. A failure keeps its own error and
    removes the temporary file, which Windows can only delete once it is closed.
    """
    path = Path(path)
    file = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(file.name)
    try:
        with file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def backup(settings, cache=None):
    preferences = {key: settings[key] for key in ("games", "cabinet_layout", "display_profiles",
                                                   "display_profile", "lcd_monitor",
                                                   "vpx_arguments") if key in settings}
    data = {"format": BACKUP_FORMAT, "version": 1, "preferences": preferences}
    if cache is not None:
        data["card_cache"] = bool(cache)
    return data


def read_backup(path):
    from spike2_vpx import cabinet
    from spike2_vpx.player import game_from_row

    with Path(path).open("rb") as file:
        payload = file.read(2_000_001)
    if len(payload) > 2_000_000:
        raise ValueError("This library backup exceeds the supported size.")
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise ValueError("Choose a SPIKE 2 VPX library backup in JSON format.") from exc
    if (not isinstance(data, dict) or data.get("format") != BACKUP_FORMAT
            or type(data.get("version")) is not int or data["version"] != 1):
        raise ValueError("This SPIKE 2 VPX backup format is unsupported.")
    preferences = data.get("preferences")
    if not isinstance(preferences, dict) or ("card_cache" in data and type(data["card_cache"]) is not bool):
        raise ValueError("The backup is missing its preferences.")
    games = preferences.get("games", [])
    if not isinstance(games, list) or any(game_from_row(row) is None for row in games):
        raise ValueError("The backup contains an invalid game pairing.")
    for row in games:
        if not re.fullmatch(r"[a-z0-9_-]+", row["title"]):
            raise ValueError("The backup contains an invalid game title.")
        imported = row.get("imported_set", "")
        if not isinstance(imported, str) or (imported and not re.fullmatch(r"[a-z0-9_]+", imported)):
            raise ValueError("The backup contains an invalid ROM set name.")
        for key, suffixes in (("image", {".zip"} if imported else {".raw"}), ("table", {".vpx"}),
                              ("source_card", {".raw", ".zip"}),
                              ("vpmu_table", {".vpx"}), ("original_table", {".vpx"}),
                              ("vpmu_original", {".vpx"}), ("artwork", {".png", ".gif"})):
            path = row.get(key, "")
            if not isinstance(path, str) or (path and (not Path(path).is_absolute()
                    or Path(path).suffix.casefold() not in suffixes or any(c in path for c in "\x00\r\n"))):
                raise ValueError(f"The backup contains an invalid {key} path.")
        for key in ("speaker_led_level", "rail_led_level"):
            value = row.get(key)
            if value is not None and (type(value) is not int or not 0 <= value <= 100):
                raise ValueError("The backup contains an invalid LED light level.")
    profiles = preferences.get("display_profiles", {})
    if not isinstance(profiles, dict) or set(profiles) - set(PROFILES):
        raise ValueError("The backup contains an invalid display profile.")
    for layout in [preferences.get("cabinet_layout", {}), *profiles.values()]:
        if not isinstance(layout, dict) or any(role not in (*cabinet.ROLES, "playfield", "backglass")
                                                or not isinstance(key, str)
                                                for role, key in layout.items()
                                                if role not in (cabinet.LCD_RECT, cabinet.EMBED_RECT)):
            raise ValueError("The backup contains an invalid display assignment.")
        if cabinet.LCD_RECT in layout:
            cabinet.lcd_rectangle(layout[cabinet.LCD_RECT])
            if layout.get("lcd") == cabinet.WINDOWED_LCD:
                raise ValueError("The backup assigns a Stern LCD region in windowed mode.")
        if cabinet.EMBED_RECT in layout:
            cabinet.lcd_rectangle(layout[cabinet.EMBED_RECT])
    arguments = preferences.get("vpx_arguments", "")
    if not isinstance(arguments, str) or any(char in arguments for char in "\x00\r\n"):
        raise ValueError("The backup contains invalid VPX launch arguments.")
    if preferences.get("display_profile", "Desktop") not in PROFILES:
        raise ValueError("The backup contains an invalid active display profile.")
    legacy = preferences.get("lcd_monitor", 0)
    if type(legacy) is not int or legacy < 0:
        raise ValueError("The backup contains an invalid LCD setting.")
    return backup(preferences, data.get("card_cache"))


def app_version():
    app = Path(__file__).resolve().parents[1]
    try:
        version = (app / "VERSION").read_text(encoding="ascii").strip()
        if version:
            return version
    except (OSError, UnicodeError):
        pass
    bundled = app / "python"
    if platform.system() == "Windows" and Path(sys.executable).resolve().parent == bundled:
        import winreg
        try:
            key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\SPIKE2-VPX_is1"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as handle:
                return winreg.QueryValueEx(handle, "DisplayVersion")[0]
        except OSError:
            pass
    return "Source checkout"


LAUNCHES = 3            # recent launches in a report
LAUNCH_LINES = 200      # most lines of one launch


def private(text):
    """*text* without the user's profile folder, user name or email addresses."""
    home = Path.home()
    forms = {str(home), home.as_posix(), str(home).replace("\\", "\\\\")}
    if home.drive:
        forms.add(f"/mnt/{home.drive[0].lower()}{home.as_posix()[len(home.drive):]}")
    for form in sorted(forms, key=len, reverse=True):
        text = re.sub(re.escape(form), "%USERPROFILE%", text, flags=re.IGNORECASE)
    if home.name:
        text = re.sub(rf"(?<=[\\/]){re.escape(home.name)}(?=[\\/]|$)", "<user>", text,
                      flags=re.IGNORECASE | re.MULTILINE)
    return re.sub(r"\b[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}\b", "[email removed]", text)


def _tail(path, size):
    with path.open("rb") as file:
        end = file.seek(0, 2)
        file.seek(max(0, end - size))
        return file.read()


def launches(log_path):
    """The setup log's lines for the last LAUNCHES launches, oldest first."""
    from spike2_vpx.player import BEGINS, LAUNCH

    lines = [line for line in _tail(log_path, 4 * 2**20).decode("utf-8", errors="replace").splitlines()
             if len(parts := line.split(" ", 2)) == 3 and parts[2].startswith(f"{LAUNCH} ")]
    starts = [n for n, line in enumerate(lines) if f" {LAUNCH} {BEGINS}: " in line][-LAUNCHES:]
    return [lines[start:end] if end - start <= LAUNCH_LINES else
            [*lines[start:start + LAUNCH_LINES - 1], lines[end - 1]]
            for start, end in zip(starts, [*starts[1:], len(lines)])]


def settings_lines(setup):
    from spike2_vpx import vpx
    from spike2_vpx.player import game_from_row

    settings = setup.settings
    exe = setup.vpx_executable()
    version = vpx.dotted(vpx.vpx_file_version(exe)) if exe else ""
    lines = [f"VPX: {Path(exe).name + ' ' + (version or 'of unknown version') if exe else 'none chosen'}",
             f"VR: {'on' if setup.vr_wanted() else 'off'}",
             f"Display profile: {settings.get('display_profile', 'Desktop')}",
             f"Display layout: {json.dumps(settings.get('cabinet_layout'))}",
             f"VPX launch arguments: {redact_log_paths(settings.get('vpx_arguments') or 'none')}", "", "Library"]
    games = settings.get("games")
    for row in games if isinstance(games, list) else ():
        game = game_from_row(row)
        if game:
            lines.append(f"{game.title}: code version {game.image_version or 'unknown'}, "
                         f"table {Path(game.vpmu_table).name or 'none'}, "
                         f"LED rails {game.rail_led_level}%, speakers {game.speaker_led_level}%")
    if exe:
        lines.extend(("", *vpx_display_lines(exe)))
    return lines


# What VPX shows where, and which plugins it loads: the extra screens' whole
# sections, the playfield's keys, and each plugin's Enable.
VPX_SCREENS = {"backglass", "scoreview", "topper"}
VPX_PLAYFIELD = {"display", "playfielddisplay", "bgset"}


def vpx_display_lines(exe):
    from spike2_vpx import vpx

    ini = vpx.bgfx_ini(Path(exe))
    values = vpx.vpx_ini_values(ini)
    lines = [f"VPX display settings, from {ini.name}" if values else f"VPX display settings: {ini.name} not found"]
    for (section, key), (name, written, value) in values.items():
        if value and (section in VPX_SCREENS or (section == "player" and key in VPX_PLAYFIELD)
                      or (section.startswith("plugin.") and key == "enable")):
            lines.append(redact_log_paths(f"[{name}] {written} = {value}"))
    return lines


PRIVATE_PATH = re.compile(
    r"""["'](?:[A-Za-z]:[\\/]|\\\\)[^"'\r\n]*["']|[A-Za-z]:[\\/].*|/mnt/[a-z]/.*|/home/.*|\\\\[^\s].*"""
)


def redact_log_paths(text):
    return PRIVATE_PATH.sub("[path removed]", text)


def report(setup, checks):
    lines = ["SPIKE 2 VPX support report", datetime.now(timezone.utc).isoformat(timespec="seconds"),
             f"App version: {app_version()}", "Runtime: Windows-native",
             f"Windows: {platform.version()}", f"Python: {platform.python_version()}", "", "== Setup checks"]
    lines.extend(f"{key}: {check.state}: {redact_log_paths(check.detail)}" for key, check in checks.items())
    lines.extend(("", "== Settings"))
    try:
        lines.extend(settings_lines(setup))
    except (OSError, ValueError) as exc:
        lines.append(f"Could not read settings: {redact_log_paths(str(exc))}")
    try:
        from spike2_vpx import dof_migration
        assessment = getattr(setup, "dof_assessment", None)
        if assessment is None:
            assessment = dof_migration.assess_dof_setup(
                setup.settings,
                vpx_exe=setup.vpx_executable(),
                vpx_arguments=setup.dof_arguments(),
            )
        lines.extend(("", dof_migration.build_dof_diagnostics(assessment, redact_paths=True)))
    except Exception as exc:  # noqa: BLE001
        lines.extend(("", f"== DOF Diagnostics\nUnavailable: {redact_log_paths(str(exc))}"))
    try:
        recent_launches = launches(setup.log_path)
    except OSError:
        recent_launches = []
    lines.extend(("", f"== Last {len(recent_launches)} launch(es), from setup.log"))
    for launch in recent_launches:
        lines.extend(("", *(redact_log_paths(line) for line in launch)))

    lines.extend(("", "== Recent errors"))
    try:
        tail = _tail(setup.log_path, 32768).decode("utf-8", errors="replace")
    except OSError:
        tail = ""
    errors = [line for line in tail.splitlines() if not line[:1].isspace() and re.search(
        r"(?:error|exception)\b|\b(?:fail(?:ed|ure)?|denied|timeout|exited)\b", line, re.IGNORECASE)]
    lines.extend(f"setup.log: {redact_log_paths(line)[:300]}" for line in errors[-10:])
    return private("\n".join(lines) + "\n")


def write_report(path, text):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("support-report.txt", text)
    atomic_write(path, buffer.getvalue())
