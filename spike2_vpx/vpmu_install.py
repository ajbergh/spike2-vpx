"""Confirmed, reversible updates of the selected VPX player's VPMU files."""

from contextlib import contextmanager
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from spike2_vpx import payloads, standalone as st, support, vpx

# This Spike 3 special build ships its VPMU plugin separately (built locally from the fork).
# Never let the stock updater replace it in the selected player.
LOCAL_SPIKE3_LOCK = True
LOCK_MESSAGE = ("This Spike 3 build uses a locally built VPMU plugin. Installing, repairing, "
                "restoring or automatically updating VPMU is disabled so the local plugin is kept. "
                "An interrupted earlier update can still be restored.")


def _refuse_locked():
    if LOCAL_SPIKE3_LOCK:
        raise ValueError(LOCK_MESSAGE)


@contextmanager
def closed_player(exe):
    import win32api
    import win32file

    if not vpx.native_player_supported(exe):
        raise ValueError("Select Windows x64 VPX 10.9 BGFX build 7092 or later.")
    # An exclusive handle also prevents launching this player during deployment.
    try:
        handle = win32file.CreateFile(str(exe), win32file.GENERIC_READ, 0, None,
                                      win32file.OPEN_EXISTING, 0, None)
    except win32api.error as exc:
        raise ValueError("Close VPX and check access to the selected player.") from exc
    try:
        tasklist = Path(win32api.GetSystemDirectory()) / "tasklist.exe"
        listing = subprocess.run([tasklist, "/FO", "CSV", "/NH"], capture_output=True, timeout=15,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        names = [row[0].casefold() for row in csv.reader(listing.stdout.decode("mbcs", "replace").splitlines())
                 if len(row) >= 2 and row[1].isdigit()]
        if listing.returncode or not names:
            raise ValueError("Could not confirm that VPX is closed.")
        if any(name.startswith("vpinball") and name.endswith(".exe") for name in names):
            raise ValueError("Close all Visual Pinball players before changing VPMU files.")
        yield
    finally:
        handle.Close()


def _plain(path):
    if path.is_symlink() or path.is_junction() or path.resolve() != path.absolute():
        raise ValueError(f"Refusing a redirected path. Use a separate player copy instead. {path}")
    return path


def _digest(path):
    return payloads.file_sha256(path) if _plain(path).exists() else None


def _root(data, exe):
    return _plain(data / "standalone/backups" / st.profile(data, exe).stem)


def automatic_policy(settings, exe):
    policy = settings.get("vpmu_automatic")
    if isinstance(policy, dict) and policy.get("player") == str(exe) and isinstance(policy.get("files"), dict):
        return policy


def automatic_preview(data, exe, args, asset, progress):
    """Never automatically change shared roaming files or duplicate installations."""
    _refuse_locked()
    if not vpx.native_player_supported(exe):
        raise ValueError("Choose a supported VPX 10.9 BGFX player.")
    require_complete(data, exe)
    preview = st.verify_vpmu(data, exe, args, asset, progress)
    if preview.duplicate or any(item.release is None or item.path != exe.parent / item.release
                                for item in preview.files):
        raise ValueError("Automatic updates require a single player-local installation. Use Verify VPMU.")
    return preview


def authorize(data, exe, args, asset, progress):
    _refuse_locked()
    preview = automatic_preview(data, exe, args, asset, progress)
    if any(item.action == "Replace" for item in preview.files):
        raise ValueError("Review existing file differences with Install or repair VPMU before opting in.")
    return dict(player=str(exe), files={str(i.path): i.installed_sha256 for i in preview.files})


def automatic_update(data, exe, args, check, policy, progress):
    """Only advance reviewed bytes to a freshly verified stable release."""
    _refuse_locked()
    if not check.asset or check.error or not check.fresh() or check.asset.version != check.version:
        raise ValueError("No fresh VPMU release metadata. Try again online.")
    if not policy or automatic_policy({"vpmu_automatic": policy}, exe) is None:
        raise ValueError("Automatic updates are not enabled for this player.")
    preview = automatic_preview(data, exe, args, check.asset, progress)
    if {str(i.path): i.installed_sha256 for i in preview.files} != policy["files"]:
        raise ValueError("Local files changed. Review the installation and enable automatic updates again.")
    installed = st.plugins(exe, args).get("vpmu")
    if installed and not (() < st.version_number(installed.version) <= st.version_number(check.version)):
        raise ValueError("Automatic update refused an unknown version or downgrade.")
    if any(item.action != "Keep" for item in preview.files):
        apply(data, exe, args, check.asset, preview, progress)
    return dict(player=str(exe), files={str(i.path): i.release_sha256 for i in preview.files})


def has_pending_backup(data, exe):
    try:
        record = _record(data, exe)
    except (OSError, ValueError, TypeError, AttributeError):
        return False
    return bool(record and record.get("state") == "pending")


def _record(data, exe):
    root = _root(data, exe)
    journal = _plain(root / "latest.json")
    if not journal.exists():
        return None
    record = json.loads(journal.read_text(encoding="utf-8"))
    if (not isinstance(record, dict) or record.get("player") != str(exe.resolve())
            or record.get("state") not in ("pending", "installed", "restored")
            or not isinstance(record.get("id"), str) or not re.fullmatch("[0-9a-f]{32}", record["id"])
            or not isinstance(record.get("files"), list) or not record["files"]):
        raise ValueError(f"Invalid VPMU backup record in {root}.")
    seen = set()
    for row in record["files"]:
        if (not isinstance(row, dict) or not isinstance(row.get("path"), str)
                or not {"before", "after"} <= row.keys() or str(Path(row["path"])).casefold() in seen
                or not isinstance(row["after"], str)
                or any(not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value)
                       for value in (row["before"], row["after"]) if value is not None)):
            raise ValueError(f"Invalid VPMU backup entry in {root}.")
        seen.add(str(Path(row["path"])).casefold())
    return record


def require_complete(data, exe):
    if not (data / "standalone/backups").exists():
        return
    previous = _record(data, exe)
    if previous and previous["state"] == "pending":
        raise ValueError("A VPMU file change was interrupted. Use Setup > VPX & plugins > Restore VPMU first.")


def _save(root, record, state):
    record["state"] = state
    support.atomic_write(root / "latest.json", json.dumps(record, indent=2).encode())


def _allowed(exe, args):
    roots = (exe.parent, st.preferences(exe, args))
    files = {folder / st.release_path(name) for folder in roots
             for name in (*st.PLUGIN_FILES, *st.SYSTEM_SCRIPTS, st.ANGLE_NOTICE)}
    return files | {exe.parent / st.MARKER}


def _backup_name(path, exe, args):
    """Where in a backup a destination's bytes are kept. Older records used only the file name."""
    for root in (exe.parent / "plugins/vpmu", st.preferences(exe, args) / "plugins/vpmu"):
        try:
            relative = path.relative_to(root)
        except ValueError:
            continue
        return relative
    return Path(path.name)


def _restore(root, record, allowed, exe, args):
    backup = _plain(root / record["id"])
    actions = []
    for row in reversed(record["files"]):
        path = Path(row["path"])
        if path not in allowed:
            raise ValueError(f"Backup does not match this player and profile. {path}")
        before, after = row["before"], row["after"]
        current = _digest(path)
        if current == before:
            continue  # Already restored, or interrupted before publication.
        if current != after:
            raise ValueError(f"File changed since the update. Preserving {path}.")
        original = None
        if before is not None:
            saved = next((backup / name for name in (_backup_name(path, exe, args), Path(path.name))
                          if (backup / name).is_file()), None)
            if saved is None:
                raise ValueError(f"Backup is missing {path.name}.")
            original = _plain(saved).read_bytes()
            if sha256(original).hexdigest() != before:
                raise ValueError(f"Backup checksum failed for {path.name}.")
        actions.append((path, before, after, original))
    # Validate the entire restore before touching any destination.
    if record["state"] != "pending":
        _save(root, record, "pending")
    for path, before, after, original in actions:
        if _digest(path) != after:
            raise ValueError(f"File changed during restore. Preserving {path}.")
        if original is None:
            path.unlink()
        else:
            support.atomic_write(path, original)
        if _digest(path) != before:
            raise ValueError(f"Restore verification failed for {path}.")
    _save(root, record, "restored")


def restore_preview(data, exe, args):
    if LOCAL_SPIKE3_LOCK:
        try:
            record = _record(data, exe)
        except (OSError, ValueError, TypeError, AttributeError):
            record = None
        if not record or record.get("state") != "pending":
            raise ValueError(LOCK_MESSAGE)
    else:
        record = _record(data, exe)
    if not record or record["state"] == "restored":
        raise ValueError("No VPMU backup is waiting to be restored for this player.")
    allowed = _allowed(exe, args)
    for row in record["files"]:
        if Path(row["path"]) not in allowed:
            raise ValueError("Select the same VPX player and preferences folder used for the update.")
    return record


def restore(data, exe, args, preview):
    if LOCAL_SPIKE3_LOCK and (not isinstance(preview, dict) or preview.get("state") != "pending"):
        raise ValueError(LOCK_MESSAGE)
    with closed_player(exe):
        if restore_preview(data, exe, args) != preview:
            raise ValueError("The backup changed. Review it again.")
        _restore(_root(data, exe), preview, _allowed(exe, args), exe, args)


def apply(data, exe, args, asset, preview, progress):
    """Recheck the reviewed files, then journal every change before the first write."""
    _refuse_locked()
    root = _root(data, exe)
    require_complete(data, exe)
    archive = st.fetch(data, asset, progress)
    with TemporaryDirectory(dir=archive.parent) as tmp:
        stage = Path(tmp)
        st.unpack(archive, stage, plugin=True)
        entry = st.read_plugin(stage / "plugins/vpmu/plugin.cfg")
        if not entry or entry.id.casefold() != "vpmu" or not entry.available or entry.version != asset.version:
            raise ValueError("The staged VPMU plugin does not match the release.")
        allowed = _allowed(exe, args)
        with closed_player(exe):
            require_complete(data, exe)
            if st.compare_vpmu(exe, args, stage) != preview:
                raise ValueError("The installation changed after preview. Check the files again.")
            changes = [item for item in preview.files if item.action != "Keep"]
            if not changes:
                return None
            marker = exe.parent / st.MARKER
            if marker.is_file():
                original = _plain(marker).read_bytes()
                stamp = json.loads(original)
                if not isinstance(stamp, dict) or "vpx" not in stamp:
                    raise ValueError(f"Unrecognized managed player record. Check {marker}.")
                stamp.update(vpmu=asset.version, vpmu_sha256=asset.sha256)
                content = json.dumps(stamp, indent=2).encode()
                (stage / st.MARKER).write_bytes(content)
                changes.append(st.FileComparison(marker, sha256(original).hexdigest(), sha256(content).hexdigest(),
                                                 Path(st.MARKER)))

            progress("Backing up VPMU files")
            record = dict(id=uuid4().hex, player=str(exe.resolve()), version=asset.version, files=[])
            backup = root / record["id"]
            backup.mkdir(parents=True)
            for item in changes:
                path = item.path
                if path not in allowed or _digest(path) != item.installed_sha256:
                    raise ValueError(f"Unexpected destination or changed file. {path}")
                if item.installed_sha256 is not None:
                    saved = backup / _backup_name(path, exe, args)
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    saved.write_bytes(path.read_bytes())
                    if _digest(saved) != item.installed_sha256:
                        raise ValueError(f"Backup verification failed for {path}.")
                record["files"].append(dict(path=str(path), before=item.installed_sha256, after=item.release_sha256))
            _save(root, record, "pending")
            try:
                progress("Installing VPMU " + asset.version)
                for item in changes:
                    path = item.path
                    if path != marker and item.release is None:
                        raise ValueError(f"Unknown release file for {path}.")
                    source = stage / (st.MARKER if path == marker else item.release)
                    content = source.read_bytes()
                    if sha256(content).hexdigest() != item.release_sha256 or _digest(path) != item.installed_sha256:
                        raise ValueError(f"File changed during update. {path}")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    support.atomic_write(path, content)
                progress("Verifying installed VPMU files")
                if any(_digest(item.path) != item.release_sha256 for item in preview.files):
                    raise ValueError("Installed VPMU checksums differ from the release.")
                if changes[-1].path == marker and _digest(marker) != changes[-1].release_sha256:
                    raise ValueError("Managed player record verification failed.")
                _save(root, record, "installed")
            except Exception as error:
                try:
                    _restore(root, record, allowed, exe, args)
                except Exception as recovery:
                    raise RuntimeError(f"Update failed ({error}). Restore VPMU from {backup}. {recovery}") from recovery
                raise RuntimeError(f"Update failed. Previous files restored. {error}") from error
            return backup
