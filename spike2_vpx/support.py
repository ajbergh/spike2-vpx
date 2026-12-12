"""Portable preferences and previewable support reports."""

from collections import Counter
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import platform
import re
from math import pi, sin
from struct import pack
import sys
from tempfile import NamedTemporaryFile
import wave
from zipfile import ZIP_DEFLATED, ZipFile


PROFILES = ("Desktop", "Cabinet")
BACKUP_FORMAT = "spike2-vpx-library"


def atomic_write(path, content):
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(content)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def backup(settings, cache=None):
    preferences = {key: settings[key] for key in ("games", "cabinet_layout", "display_profiles",
                                                   "display_profile", "lcd_monitor", "volume",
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
                              ("vpmu_table", {".vpx"}), ("original_table", {".vpx"}),
                              ("vpmu_original", {".vpx"}), ("artwork", {".png", ".gif"})):
            path = row.get(key, "")
            if not isinstance(path, str) or (path and (not Path(path).is_absolute()
                    or Path(path).suffix.casefold() not in suffixes or any(c in path for c in "\x00\r\n"))):
                raise ValueError(f"The backup contains an invalid {key} path.")
    profiles = preferences.get("display_profiles", {})
    if not isinstance(profiles, dict) or set(profiles) - set(PROFILES):
        raise ValueError("The backup contains an invalid display profile.")
    for layout in [preferences.get("cabinet_layout", {}), *profiles.values()]:
        if not isinstance(layout, dict) or any(role not in cabinet.ROLES or not isinstance(key, str)
                                                for role, key in layout.items() if role != cabinet.LCD_RECT):
            raise ValueError("The backup contains an invalid display assignment.")
        if cabinet.LCD_RECT in layout:
            cabinet.lcd_rectangle(layout[cabinet.LCD_RECT])
            if layout.get("lcd") == cabinet.WINDOWED_LCD:
                raise ValueError("The backup assigns a Stern LCD region in windowed mode.")
    volume = preferences.get("volume", 100)
    if type(volume) is not int or not 0 <= volume <= 100:
        raise ValueError("The backup contains an invalid volume.")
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
SESSION_BYTES = 256 * 1024      # most of one log's last session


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


# Switch and coil changes: controller.log has one a line ("sw 1074 -> id 74 = 1",
# "sol 46 -> 0"); a run's own log has all of one moment's switches on a line
# ("[event] [sw] 175806 ms -70v -71v", the letter saying what set it). A run's
# log releases every switch as the game stops, so its last states say nothing.
CONTROLLER_CHANGE = re.compile(r"^(?P<when>\d\d:\d\d:\d\d) (?P<kind>sw|sol) (?P<number>\d+) -> "
                               r"(?:id (?P<id>\d+) = )?(?P<state>\S+)$")
RUN_SWITCHES = re.compile(r"^\[event\] \[sw\] (?P<when>\d+ ms)(?P<changes>(?: [+-]\d+[a-z])+)$")
RUN_SWITCH = re.compile(r"(?P<sign>[+-])(?P<number>\d+)(?P<by>[a-z])")
# Build inputs and a binary in the runtime's settings dump.
UNUSED_CONFIG = re.compile(r"^\[watch\] cfg \w+_(?:SRCS|B64)=")
REPEATS = 3     # lines kept of each repeated kind, besides its last


def changes(line):
    """The switch and coil changes a log line records, as (when, [(kind,
    number, state)]), or None."""
    if found := CONTROLLER_CHANGE.match(line):
        return found["when"], [("switch" if found["kind"] == "sw" else "coil", int(found["number"]),
                                found["state"])]
    if found := RUN_SWITCHES.match(line):
        return found["when"], [("switch", int(change["number"]), None)
                               for change in RUN_SWITCH.finditer(found["changes"])]
    return None


def condense(text):
    """*text* with switch and coil changes tallied per number, and of any
    other line that repeats (numbers aside) only its first REPEATS and its last."""
    lines = [line for line in text.splitlines() if not UNUSED_CONFIG.match(line)]
    tallies, kinds, kept = {}, [], []
    for line in lines:
        if recorded := changes(line):
            when, moments = recorded
            for kind, number, state in moments:
                tally = tallies.setdefault((kind, number), {"changes": 0, "first": when})
                tally.update(changes=tally["changes"] + 1, last=when, state=state)
            kinds.append(None)
        else:
            # Numbers aside, hex ones too: addresses and the LCD clips' hashes.
            kinds.append(re.sub(r"[0-9a-fA-F]*\d[0-9a-fA-F]*", "#", line))
    seen, last = Counter(), {kind: n for n, kind in enumerate(kinds)}
    for n, (line, kind) in enumerate(zip(lines, kinds)):
        if kind is not None:
            seen[kind] += 1
            if seen[kind] <= REPEATS or last[kind] == n:
                kept.append(line)
    left_out = sorted(((count - REPEATS - 1, kind) for kind, count in seen.items() if count > REPEATS + 1),
                      reverse=True)
    if left_out:
        kept += ["", f"Repeated lines left out (each kind keeps its first {REPEATS} and its last):"]
        kept += [f"{count} x {kind}" for count, kind in left_out]
    if tallies:
        kept += ["", "Switch and coil changes: number, changes, first and last, and last state where the log "
                     "keeps it"]
        kept += [f"{kind} {number}: {t['changes']}, {t['first']} to {t['last']}"
                 + (f", {t['state']}" if t["state"] is not None else "")
                 for (kind, number), t in sorted(tallies.items())]
    return "\n".join(kept) + "\n"


def last_session(path, marker):
    """The lines of *path* from the last one holding *marker*; the log's end
    when no line holds it."""
    data = _tail(path, 32 * 2**20)
    start = data.rfind(marker.encode())
    if start < 0:
        data = data[-SESSION_BYTES:]
    else:
        data = data[data.rfind(b"\n", 0, start) + 1:]
    return data.decode("utf-8", errors="replace")


def excerpt(session):
    """A session condensed, at most SESSION_BYTES of it: its start and its end."""
    text = condense(session)
    if len(text) > SESSION_BYTES:
        half = SESSION_BYTES // 2
        text = f"{text[:half]}\n[... {len(text) - 2 * half} characters left out ...]\n{text[-half:]}"
    return text


# The switches the table had set when the game came up, by id ("36=0 69=1 …").
BOOT_SWITCHES = re.compile(r" handed the game \d+ switch\(es\) the table set while it booted: (?P<states>.*)$")


def trough_line(session, mapping):
    """How many balls a controller.log session's trough held when the game came
    up, at most and at the end, against the balls the table's map gives it.
    "" when the map names no trough."""
    trough = (mapping or {}).get("trough")
    if not isinstance(trough, dict):
        return ""
    ids, balls = trough.get("switches"), trough.get("balls", 6)
    if not isinstance(ids, list) or not ids or any(type(value) is not int for value in ids) or type(balls) is not int:
        return ""
    closed, start, most = {}, None, 0
    for line in session.splitlines():
        if found := BOOT_SWITCHES.search(line):
            closed.update((int(n), state != "0") for n, state in re.findall(r"(\d+)=(\d+)", found["states"]))
            start = sum(closed.get(n, False) for n in ids)
        elif (found := CONTROLLER_CHANGE.match(line)) and found["id"]:
            closed[int(found["id"])] = found["state"] != "0"
        else:
            continue
        if start is not None:
            most = max(most, sum(closed.get(n, False) for n in ids))
    words = f"Trough: {balls} balls on switches {', '.join(map(str, ids))}: "
    if start is None:
        return words + "the game never came up"
    end = sum(closed.get(n, False) for n in ids)
    words += f"{start} when the game came up, at most {most}, {end} at the end"
    if start < balls:
        words += f"; {balls - start} missing when the game came up"
    if most > balls:
        words += "; more balls than the table has"
    return words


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
    from spike2_vpx.player import game_from_row
    import vpxsetup

    settings = setup.settings
    vr = setup.vr_wanted()
    exe = setup.vpx_executable(vr=vr)
    version = vpxsetup.dotted(vpxsetup.vpx_file_version(exe)) if exe else ""
    legacy_vpx = setup.legacy_vpx_selected()
    lcd = ("Stern LCD: separate Windows window" if legacy_vpx
           else f"Native Stern LCD: {'on' if setup.native_lcd_wanted() else 'off'}")
    dof_backend = settings.get("dof_backend", "auto")
    lines = [f"VPX: {Path(exe).name + ' ' + (version or 'of unknown version') if exe else 'none chosen'}",
             f"VR: {'on' if vr else 'off'}", lcd, f"DOF backend: {dof_backend}",
             f"Display profile: {settings.get('display_profile', 'Desktop')}",
             f"Display layout: {json.dumps(settings.get('cabinet_layout'))}",
             f"Volume: {settings.get('volume', 100)}",
             f"VPX launch arguments: {redact_log_paths(settings.get('vpx_arguments') or 'none')}", "", "Library"]
    games = settings.get("games")
    for row in games if isinstance(games, list) else ():
        game = game_from_row(row)
        if game:
            release = f" ({game.table_release})" if game.table_release else ""
            lines.append(f"{game.title}: SD card {game.image_version or 'of unknown version'}, "
                         f"table {Path(game.table).name or 'none'}{release}")
    if exe:
        lines.extend(("", *vpx_display_lines(exe, setup)))
    return lines


# What VPX shows where, and which plugins it loads: the extra screens' whole
# sections, the playfield's keys, and each plugin's Enable.
VPX_SCREENS = {"backglass", "scoreview", "topper"}
VPX_PLAYFIELD = {"display", "playfielddisplay", "bgset"}


def player_ini(setup, exe):
    from spike2_vpx import standalone
    from play_spike2 import legacy_vpx_ini
    from vpxsetup import vpx_is_bgfx

    if vpx_is_bgfx(exe):
        return standalone.source_ini(setup.data, Path(exe), setup.settings.get("vpx_arguments") or "")
    return legacy_vpx_ini(Path(exe))


def vpx_display_lines(exe, setup):
    from padvpx import vpx_ini_values

    ini = player_ini(setup, exe)
    values = vpx_ini_values(ini)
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
    import padlaunch
    from spike2_vpx import log_health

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
            vpx_args = setup.settings.get("vpx_arguments", "")
            assessment = dof_migration.assess_dof_setup(
                setup.settings,
                vpx_exe=setup.vpx_executable(),
                vpx_arguments=vpx_args if isinstance(vpx_args, str) else "",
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

    directory = setup.log_path.parent
    controller_log = directory / "play" / "controller.log"
    try:
        native_logs = sorted((directory / "native").glob("*.log"),
                             key=lambda file: file.stat().st_mtime, reverse=True)[:2]
    except OSError:
        native_logs = []
    for path in native_logs:
        try:
            with path.open(encoding="utf-8", errors="replace") as file:
                file.readline(4096)  # The first line contains the local image path.
                label = file.readline(4096).strip()
            if label == "Untested card build" or re.fullmatch(r"Tested card build [0-9.]+", label):
                lines.append(f"Native runtime: {label}")
        except OSError:
            pass

    health = []
    renderer_hint = ""
    try:
        import vpxsetup
        exe = setup.vpx_executable(vr=setup.vr_wanted())
        if exe:
            renderer_hint = vpxsetup.renderer_advice(exe)
    except OSError:
        pass
    for path in native_logs[:1]:
        try:
            health.extend(log_health.summarize(_tail(path, 2**20).decode("utf-8", errors="replace"),
                                               vr=setup.vr_wanted(), renderer_hint=renderer_hint))
        except OSError:
            pass
    try:
        health.extend(log_health.dof_hints(_tail(controller_log, 32768).decode("utf-8", errors="replace")))
    except OSError:
        pass
    if health:
        lines.extend(("", "== Log health", *health))

    lines.extend(("", "== Recent errors"))
    logs = [(name, directory / name) for name in ("setup.log", "player.log",
                                                  "controller-registration.log")]
    logs.append(("controller.log", controller_log))
    logs.extend(("native runtime log", file) for file in native_logs)
    for name, path in logs:
        try:
            tail = _tail(path, 32768).decode("utf-8", errors="replace")
        except OSError:
            continue
        errors = [line for line in tail.splitlines() if not line[:1].isspace() and re.search(
            r"(?:error|exception)\b|\b(?:fail(?:ed|ure)?|denied|timeout|exited)\b", line, re.IGNORECASE)]
        lines.extend(f"{name}: {redact_log_paths(line)[:300]}" for line in errors[-10:])

    try:
        session = last_session(controller_log, padlaunch.CONTROLLER_RUN)
    except OSError:
        session = ""
    if session:
        lines.extend(("", "== Last controller session"))
        title = re.search(rf"{re.escape(padlaunch.CONTROLLER_RUN)} ([A-Za-z0-9_-]+)", session)
        if title:
            try:
                trough = trough_line(session, padlaunch.table_map(title[1]))
            except (AttributeError, TypeError, ValueError):
                trough = f"Trough data unavailable for {title[1]}."
            if trough:
                lines.extend((trough, ""))
        lines.append(excerpt(redact_log_paths(session)))
    if native_logs:
        try:
            session = _tail(native_logs[0], SESSION_BYTES).decode("utf-8", errors="replace")
        except OSError:
            session = ""
        if session:
            if session.startswith("Card "):
                session = session.partition("\n")[2]
            lines.extend(("", "== Last native engine log", excerpt(redact_log_paths(session))))
    return private("\n".join(lines) + "\n")


def settings_bundle(setup, game=None):
    """Return only shareable fields. Never serialize the settings dict, INI or a game row."""
    import padvpx
    import play_spike2
    import vpxsetup
    from spike2_vpx import standalone

    settings = setup.settings
    engine = settings.get("default_engine")
    volume = settings.get("volume", 100)
    profile = settings.get("display_profile")
    app = dict(version=app_version(), windows=platform.version(),
               default_engine=engine if engine in ("auto", "vpmu") else "unspike",
               volume=volume if type(volume) is int and 0 <= volume <= 100 else None,
               display_profile=profile if profile in PROFILES else "Desktop",
               vr=setup.vr_wanted(), hardware_video=settings.get("hardware_video") is not False,
               performance_logging=settings.get("perf_log") is True, dof_backend=setup.dof_backend(),
               custom_arguments=bool(settings.get("vpx_arguments")))
    if game:
        app["selected_game"] = dict(engine="vpmu" if game.uses_vpmu else "unspike",
                                    imported_zip=bool(game.imported_set), paired=bool(game.active_table),
                                    table_ini=bool(game.active_table and Path(game.active_table).with_suffix(".ini").is_file()))
    exe = setup.vpx_executable(vr=app["vr"])
    player = {"selected": bool(exe)}
    if exe:
        exe = Path(exe)
        managed = (exe.parent / standalone.MARKER).is_file()
        player.update(version=vpxsetup.dotted(vpxsetup.vpx_file_version(exe)), managed=managed,
                      bgfx=vpxsetup.vpx_is_bgfx(exe), private_profile=standalone.profile(setup.data, exe).is_file())
        args = settings.get("vpx_arguments") or ""
        try:
            ini = player_ini(setup, exe)
            values = padvpx.vpx_ini_values(ini)
            player["ini_readable"] = bool(values)
            if managed and not play_spike2._cli_pref_path(exe, args):
                args = ["-PrefPath", str(setup.data / "standalone/preferences")]
            inventory = standalone.plugins(exe, args)
        except (OSError, ValueError):
            player["ini_readable"] = False
            inventory, values = {}, {}
        player["plugins"] = {}
        for key, plugin in sorted(inventory.items()):
            version = plugin.version
            enabled = values.get(("plugin." + key, "enable"), ("", "", ""))[2]
            player["plugins"][plugin.id] = dict(
                version=version if re.fullmatch(r"v?\d+(?:\.\d+){0,4}", version) else "unknown",
                available=plugin.available, enabled={"0": False, "1": True}.get(enabled, "default"),
                source="player" if plugin.path.parent.parent == exe.parent else "preferences")
        allowed = {"player": {"bgset", "startupwizardversion", "syncmode", "maxframerate",
                              "musicvolume", "soundvolume", "playsound", "playmusic"},
                   "frontend": {"setupdone"}, "playervr": {"asktoturnon"}}
        for output in ("playfield", "scoreview", "backglass", "topper"):
            section = "player" if output == "playfield" else output
            allowed.setdefault(section, set()).update(output + suffix for suffix in (
                "output", "fullscreen", "width", "height", "wndx", "wndy", "rotation", "display"))
        player["settings"] = {}
        for (section, key), (name, written, value) in values.items():
            if key in allowed.get(section, ()) and re.fullmatch(r"-?\d{1,9}(?:\.\d{1,6})?", value):
                player["settings"].setdefault(name, {})[written] = value
    return {name: json.dumps(doc, indent=2, sort_keys=True) + "\n"
            for name, doc in (("settings.json", app), ("vpx.json", player))}


def discord_summary(files, game):
    """Only include allowlisted fields. Never copy diagnostics, paths or script text."""
    from hashlib import sha256
    from spike2_vpx import vpmu, vpmu_patch

    app, player = (json.loads(files[name]) for name in ("settings.json", "vpx.json"))
    lines = [f"SPIKE 2 VPX {app['version']} | VPX {player.get('version', 'unselected')}"]
    for key, info in player.get("plugins", {}).items():
        if key.lower() in ("vpmu", "nixie", "pinmame"):
            lines.append(f"{key} {info['version']} | enabled={info['enabled']}")
    if game:
        lines.append("Engine " + app["selected_game"]["engine"])
        if game.active_table:
            try:
                script = vpmu_patch.source_script(Path(game.active_table))
                key = vpmu.script_set(script)
                if key and key in vpmu.catalog():
                    lines.append("Set " + key)
                if script:
                    digest = sha256(script.replace("\r\n", "\n").encode()).hexdigest()
                    lines.append("VPX script SHA-256 " + digest)
            except (OSError, ValueError, RuntimeError):
                lines.append("Table script unavailable")
    return "\n".join(lines)


def write_report(path, text):
    write_bundle(path, {"support-report.txt": text})


def write_bundle(path, files):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for name, text in files.items():
            if name not in ("settings.json", "vpx.json", "support-report.txt"):
                raise ValueError("Unexpected support bundle file")
            archive.writestr(name, text)
    atomic_write(path, buffer.getvalue())


def test_tone(volume):
    import winsound

    with NamedTemporaryFile(suffix=".wav", delete=False) as file:
        path = Path(file.name)
    try:
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            samples = bytearray()
            for i in range(8000):
                envelope = min(i / 300, (7999 - i) / 300, 1)
                sample = sin(2 * pi * 523.25 * i / 16000)
                samples.extend(pack("<h", int(6500 * volume / 100 * envelope * sample)))
            audio.writeframes(samples)
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
    finally:
        path.unlink(missing_ok=True)
