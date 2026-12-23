"""Tables made for another code version of a game.

A set name carries its version, so godzilla_116 and godzilla_117 are different sets. A table can
be run with another version of the same game and edition through a .vbs file beside it, which
VPX runs instead of the table's own script. The table itself is never changed.
"""

import hashlib
import os
import re

from spike2_vpx import platforms, vpx

MARKER = "' SPIKE 2 VPX version override"
BACKUP = ".before-version-change"


class VersionMismatch(ValueError):
    """A table asks for another version or edition of the game being paired."""

    def __init__(self, requested, wanted):
        self.requested = requested
        self.wanted = wanted
        super().__init__(f"This table needs {label(requested)}; you have {label(wanted)}.")

    @property
    def can_run(self):
        """Only the same edition: Pro and LE have different lamps and toys."""
        return parts(self.requested)[1] == parts(self.wanted)[1]


def parts(name):
    """(game, edition) of a set name such as godzilla_117h, or None."""
    match = re.fullmatch(r"([a-z0-9]+(?:_[a-z0-9]+)*?)_\d+([a-z]*)", name or "")
    return (match[1], match[2]) if match else None


def same_game(first, second):
    return first != second and bool(parts(first) and parts(second)) and parts(first)[0] == parts(second)[0]


def label(name):
    """The catalog's title, or the set name for a version that VPMU does not have."""
    return platforms.machine(name).get("title") or name


def is_override(path):
    if not path.is_file():
        return False
    with path.open("rb") as file:
        return file.readline().startswith(MARKER.encode())


def _digest(table):
    return hashlib.sha256(vpx.embedded_script(table).encode("utf-8", "surrogateescape")).hexdigest()


def _header(path):
    with path.open("rb") as file:
        match = re.search(rb"set=(\w+) table=([0-9a-f]{64})", file.readline())
    return (match[1].decode(), match[2].decode()) if match else ("", "")


def check_current(table):
    """An override holds a copy of the script, so it must not outlive a table update."""
    path = table.with_suffix(".vbs")
    if is_override(path) and _header(path)[1] != _digest(table):
        raise ValueError(f"{table.name} has changed since its version override was made. "
                         "Use Choose table to set it up again.")


def retire(table, wanted=""):
    """Set aside an override that is out of date or names another set than *wanted*.

    A script that the override had replaced goes back. Nothing is deleted.
    """
    path = table.with_suffix(".vbs")
    if not is_override(path):
        return
    name, digest = _header(path)
    if digest == _digest(table) and (not wanted or name == wanted):
        return
    os.replace(path, path.with_name(path.name + ".old"))
    backup = path.with_name(path.name + BACKUP)
    if backup.is_file():
        os.replace(backup, path)


def rewrite(script, old, new):
    """Change the set that the script names, leaving comments and other text alone."""
    pad = re.search(r"(?im)^[ \t]*(?:(?:public|private)[ \t]+)?const[ \t]+padvpmuset\b", script)
    if pad:
        # PAD conversions keep cGameName for table-local features such as PuP.
        names = {"padvpmuset"}
    else:
        names = {"cgamename"} | {match.casefold() for match in
                                 re.findall(r"(?i)\.\s*gamename\s*=\s*([a-z_]\w*)", script)}
    target = re.compile(r'(?i)"' + re.escape(old) + '"')
    declares = re.compile(r"(?i)\bconst\b.*?\b(?:" + "|".join(map(re.escape, names)) + r")\s*=")
    assigns = re.compile(r'(?i)\.\s*gamename\s*=\s*"')
    lines = []
    for line in script.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        tokens = re.findall(r'"(?:[^"]|"")*"?|\'.*|[^"\']+', body)
        comment = tokens.pop() if tokens and tokens[-1].startswith("'") else ""
        code = "".join(tokens)
        if declares.search(code) or (not pad and assigns.search(code)):
            code = target.sub(f'"{new}"', code)
        lines.append(code + comment + line[len(body):])
    return "".join(lines)


def write_override(table, wanted, requested, check):
    """Make the table run *wanted*. Return the backup of a script this replaced, or None.

    *requested* reads the set a script names; *check* raises if a script would not run *wanted*.
    """
    retire(table, "-")
    path = table.with_suffix(".vbs")
    existing = path.is_file()
    script = (path.read_bytes().decode("utf-8-sig", "surrogateescape") if existing
              else vpx.embedded_script(table, errors="surrogateescape"))
    old = requested(script)
    if old == wanted:
        return None  # The script already asks for this set.
    mismatch = VersionMismatch(old, wanted)
    if not same_game(old, wanted) or not mismatch.can_run:
        raise mismatch
    changed = rewrite(script, old, wanted)
    if requested(changed) != wanted:
        raise ValueError(f"This table's script cannot be changed to {wanted} automatically.")
    check(changed)
    backup = None
    if existing:
        backup = path.with_name(path.name + BACKUP)
        if backup.exists():
            raise ValueError(f"Move {backup.name} away from the table folder, then try again.")
    header = (f"{MARKER}: set={wanted} table={_digest(table)}\r\n"
              f"' Runs {wanted} instead of {old}. Delete this file to undo it.\r\n")
    if backup:
        os.replace(path, backup)
    path.write_bytes((header + changed).encode("utf-8", "surrogateescape"))
    return backup
