#!/usr/bin/env python3
"""Inspect and prepare SPIKE 2 VPX tables.

    padvpx tables
    padvpx patch <table.vpx> [--out <folder>] [--card <image>] [--title <title>] [--vpx-exe <player>]
    padvpx prepare <table.vpx>...
    padvpx card [<title> <image>]
    padvpx library <folder>
    padvpx lcd <layout>
    padvpx player <layout>
    padvpx status

Register the controller from the SPIKE 2 VPX Setup window.
"""
import copy
import json
from hashlib import sha256
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.dirname(HERE)
for p in (HERE, RIG):
    if p not in sys.path:
        sys.path.insert(0, p)

import padisplay   # noqa: E402  where the game window goes (PAD-811)
import padlaunch   # noqa: E402
import vpxfile     # noqa: E402

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


# ------------------------------------------------------------ the tables --

def table_map_revision(title, mapping):
    """Identify the map used for a local test, independent of catalog verdicts."""
    metadata = {key: value for key, value in (mapping.get("table") or {}).items()
                if key != "vpx_compatibility"}
    content = json.dumps((title, {**mapping, "table": metadata}), sort_keys=True)
    return sha256(content.encode("utf-8")).hexdigest()


_MAPS_LOCK = threading.Lock()
_MAPS_CACHE = {}


def _maps_signature(directory):
    """Name, size and modification time of every map file, from one directory read."""
    with os.scandir(directory) as entries:
        return tuple(sorted(
            (entry.name, entry.stat().st_size, entry.stat().st_mtime_ns) for entry in entries
            if entry.name.endswith((".shadow.json", ".vpxmap.json")) and entry.is_file()))


def maps(*, include_revision=False):
    """Return bundled SPIKE 2 map metadata keyed by patch title.

    Metadata includes the native game ID, output filename, detection markers,
    and supported table release. Maps marked preferred come first.

    The parsed maps are cached until a map file is added, removed or changed.
    Each call returns its own copy, so callers may change the result.
    """
    directory = HERE
    signature = _maps_signature(directory)
    key = (directory, include_revision)
    with _MAPS_LOCK:
        cached = _MAPS_CACHE.get(key)
        if cached is None or cached[0] != signature:
            cached = _MAPS_CACHE[key] = (signature, _read_maps(directory, include_revision))
        return copy.deepcopy(cached[1])


def _read_maps(directory, include_revision):
    out = {}
    for f in sorted(os.listdir(directory)):
        if f.endswith(".shadow.json") or f.endswith(".vpxmap.json"):
            m = padlaunch.read_table_map(os.path.join(directory, f))
            if (m.get("platform") or "spike2").lower() != "spike2":
                continue
            title = m.get("title") or f.split(".")[0]
            game = m.get("game")            # same rule as padlaunch.game_for
            out[title] = {"kind": "shadow" if f.endswith(".shadow.json") else "mashup",
                          "game": game if isinstance(game, str) and game else title,
                          "map": os.path.join(directory, f), "detect": m.get("detect", []),
                          "table": m.get("table") or {},
                          "detect_not": m.get("detect_not", []),
                          "output": m.get("output", ""), "model": m.get("model", ""),
                          # names earlier releases of the map gave the patched table
                          "output_was": [n for n in m.get("output_was") or []
                                         if isinstance(n, str) and n],
                          "builds_on": m.get("builds_on"),
                          "preferred": bool(m.get("preferred")),
                          # a ROM table's map names its own patcher
                          "patcher": m.get("patcher", "patch_godzilla.py"),
                          # one patcher, several maps (TMNT's LE and Pro)
                          "patcher_takes_map": bool(m.get("patcher_takes_map")),
                          # PAD-943: which rig the title runs on (spike2 unless said)
                          "platform": (m.get("platform") or "spike2").lower(),
                          # PAD-848: off the tab's Tables list (TMNT's LE: its card
                          # starts no game in the emulator, PAD-829; the Pro plays)
                          "listed": m.get("listed", True) is not False}
            if include_revision:
                out[title]["map_revision"] = table_map_revision(title, m)
    return dict(sorted(out.items(), key=lambda kv: not kv[1]["preferred"]))


def card_title(card):
    """`foo_fighters_le-1_04_0.Release.16G.sdcard.raw` -> foo_fighters_le."""
    m = re.match(r"^([a-z0-9_]+)-\d+_\d+_\d+", os.path.basename(card or ""), re.I)
    return m.group(1).lower() if m else None


def matches_script_release(script, mapping):
    """Check the table's own release constant when the map specifies one."""
    release = (mapping.get("table") or {}).get("script_version")
    if not release:
        return True
    constant = re.escape(release["constant"])
    pattern = (rf'^[ \t]*(?:(?:public|private)[ \t]+)?const[ \t]+{constant}'
               r'[ \t]*=[ \t]*"([^"\r\n]+)"[ \t]*(?:\'[^\r\n]*)?\r?$')
    found = re.findall(pattern, script, re.IGNORECASE | re.MULTILINE)
    return len(found) == 1 and found[0] in release["values"]


def require_script_release(script, mapping):
    if not matches_script_release(script, mapping):
        name = (mapping.get("table") or {}).get("name") or mapping.get("title") or "the matching table"
        raise ValueError("This table declares a different release than the patch supports. "
                         "Select the original VPX table to prepare it again, "
                         f"or choose {name} from Supported Tables.")


def table_player_compatibility(mapping):
    """Read per-release player statuses. Missing entries are untested."""
    from vpxsetup import VPX_EXES

    table = mapping.get("table", {})
    if not isinstance(table, dict):
        raise ValueError("The JSON table metadata must be an object.")
    statuses = table.get("vpx_compatibility", {})
    if not isinstance(statuses, dict):
        raise ValueError("Table VPX compatibility must be an object.")
    known = {player["id"] for player in VPX_EXES}
    for player, entry in statuses.items():
        if player not in known:
            raise ValueError(f"Unknown VPX player in table compatibility: {player}.")
        if (not isinstance(entry, dict) or entry.get("status") not in ("verified", "incompatible", "untested")
                or not isinstance(entry.get("note", ""), str)):
            raise ValueError(f"VPX compatibility for {player} needs a verified, incompatible, or untested status "
                             "and an optional text note.")
    return statuses


class IncompatibleTablePlayer(ValueError):
    """A table map explicitly rules out the selected VPX player."""


def require_table_player(mapping, exe):
    """Reject known incompatibilities and return the status of this pairing."""
    from vpxsetup import VPX_EXES, table_player, table_player_label

    statuses = table_player_compatibility(mapping)
    player = table_player(exe) if statuses else None
    if not player:
        return "untested"
    entry = statuses.get(player["id"], {})
    status = entry.get("status", "untested")
    if status == "incompatible":
        name = (mapping.get("table") or {}).get("name") or mapping.get("title") or "This table"
        alternatives = [table_player_label(other) for other in VPX_EXES
                        if statuses.get(other["id"], {}).get("status") == "verified"]
        switch = f"Select {' or '.join(alternatives)} for this release, or choose another table release." if alternatives else (
            "Choose another release for this player in Supported Tables, or select a different VPX player.")
        note = entry.get("note", "").strip()
        detail = f" {note}" if note else ""
        raise IncompatibleTablePlayer(f"{name} is incompatible with {table_player_label(player)}.{detail} {switch}")
    return status


def matches_table_script(script, mapping):
    required = mapping.get("detect") or []
    excluded = mapping.get("detect_not") or []
    if any(not isinstance(markers, list) or any(not isinstance(word, str) or not word.strip()
                                                for word in markers)
           for markers in (required, excluded)):
        raise ValueError("Use lists of non-empty table detection markers in the map.")
    text = script.casefold()
    return (bool(required) and all(word.casefold() in text for word in required)
            and not any(word.casefold() in text for word in excluded)
            and matches_script_release(script, mapping))


def shadow_output(mapping):
    output = mapping.get("output")
    if not isinstance(output, str) or not re.fullmatch(r'[^\\/:*?"<>|\x00-\x1f]+\.vpx', output, re.I):
        raise ValueError("The shadow map must name a .vpx output file without a folder.")
    is_reserved = getattr(ntpath, "isreserved", None)
    reserved = is_reserved(output) if is_reserved else PureWindowsPath(output).is_reserved()
    if reserved:
        raise ValueError("The shadow map's .vpx output uses a reserved Windows filename.")
    return output


def user_table_maps(directory):
    """Read user maps keyed by the title the controller can load."""
    for file in sorted(Path(directory).glob("*.vpxmap.json")):
        title = file.name.removesuffix(".vpxmap.json")
        try:
            mapping = padlaunch.read_table_map(file, base_directory=HERE)
            table_player_compatibility(mapping)
            game = mapping.get("game") or title
            if (not re.fullmatch(r"[A-Za-z0-9_-]+", title)
                    or not re.fullmatch(r"[A-Za-z0-9_-]+", game)
                    or (mapping.get("platform") or "spike2").casefold() != "spike2"
                    or (mapping.get("title") or title).casefold() != title.casefold()):
                continue
        except (OSError, AttributeError, TypeError, ValueError):
            continue
        yield file, title, game, mapping


def imported_shadow_fits(script, directory):
    """Find user maps that can prepare an original via the bundled shadow patcher."""
    identity = sha256(script.encode("utf-8")).hexdigest()
    for file, title, game, mapping in user_table_maps(directory):
        try:
            if (mapping.get("_source_script_sha256", identity) != identity
                    or not isinstance(mapping.get("switches"), dict)
                    or mapping.get("patcher") or not matches_table_script(script, mapping)):
                continue
            output = shadow_output(mapping)
        except (OSError, AttributeError, KeyError, TypeError, ValueError):
            continue
        yield title, {"kind": "shadow", "game": game, "map": str(file), "detect": mapping["detect"],
                      "table": mapping.get("table") or {}, "output": output, "model": mapping.get("model", ""),
                      "platform": "spike2", "imported": True, "source_matched": "_source_script_sha256" in mapping}


def fitting(table_path, script=None, *, user_maps=None):
    """Return matching (patch title, metadata) pairs, preferred first.

    The script must contain all required markers and no excluded markers,
    matched case-insensitively. If a map sets a script version, the script
    must also declare one of the allowed values.
    """
    if script is None:
        from play_spike2 import embedded_script

        script = embedded_script(table_path)
    user_fits = dict(imported_shadow_fits(script, user_maps)) if user_maps is not None else {}
    bundled_fits = [(title, info) for title, info in maps().items()
                    if title not in user_fits and matches_table_script(script, info)]
    return [*user_fits.items(), *bundled_fits]


def choose(fits, title=None, card=None):
    """Which of the fitting maps a patch takes: the title asked for, else the
    one the card given is for, else the first with a card known
    (padlaunch.card_for), else the preferred."""
    if not fits:
        return None, None
    by = dict(fits)
    for want in (title, card_title(card)):
        if want in by:
            return want, by[want]
        if want and want != title:
            for t, info in fits:
                if info.get("game") == want:
                    return t, info
    for t, info in fits:
        if padlaunch.card_for(t, info.get("platform") or "spike2"):
            return t, info
    return fits[0]


def recognise(table_path, title=None, card=None):
    """Which title's map this table is patched with (see choose()). None
    when no map fits."""
    return choose(fitting(table_path), title, card)


def patch(table_path, outdir=None, card=None, title=None, log=None, *,
          configure_cabinet=True, user_maps=None, vpx_exe=None, prepare_for_vpx=False):
    """Patch *table_path*. *prepare_for_vpx* also makes the patched table
    ready to open in VPX itself (prepare): the command line asks for that
    where no launcher prepares it (Linux); the Windows app prepares its
    tables its own way."""
    fits = fitting(table_path, user_maps=user_maps)
    if title and title not in dict(fits):
        print("the map for %s does not fit this table; it fits: %s"
              % (title, ", ".join(t for t, _ in fits) or "none"))
        return 2
    title, info = choose(fits, title, card)
    if not title:
        print("this table is not one the kit knows; it can patch: %s" % ", ".join(
            "%s (%s)" % (t, ", ".join(i["detect"])) for t, i in maps().items()))
        return 2
    if vpx_exe:
        try:
            require_table_player(info, vpx_exe)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    others = [t for t, _ in fits if t != title]
    if others:
        print("patching for %s%s; it plays as %s too (padvpx patch --title %s)"
              % (title, " (%s)" % info["model"] if info["model"] else "",
                 " or ".join(others), others[0]))
    outdir = outdir or os.path.dirname(os.path.abspath(table_path))
    made_as = info["output"] or os.path.splitext(os.path.basename(table_path))[0] + " (PAD).vpx"
    out = os.path.join(outdir, made_as)
    # PAD-1872: patching again over a (PAD) table made from this download
    # patches into a scratch folder first, then keeps the player's own
    # changes to the old one (keep_edits)
    # PAD-2027: or a player's own (PAD) copy of this same table, shared as a
    # file (Msaint30's TMNT with Glider), whose record names another download
    again = os.path.isfile(out) and (same_download(out, table_path) or patch_of_this(out, fits))
    if not os.path.isfile(out):
        # a table patched under a name an earlier release of the map used is
        # patched again where it is, under that name
        earlier = existing_output(info, outdir)
        if earlier and earlier != made_as:
            old = os.path.join(outdir, earlier)
            if same_download(old, table_path) or patch_of_this(old, fits):
                out, again = old, True
    builds_on = maps_json(info).get("builds_on")
    if builds_on and not again:
        # PAD-2027: this title is made on top of someone's own table: without
        # it the patch would be the plain table under another name
        print("%s is made on top of %s. Put that table in your tables folder as \"%s\" (from %s), "
              "then patch again."
              % (title, builds_on.get("what", "the author's own table"), os.path.basename(out),
                 builds_on.get("url", "its author")))
        return 2
    work = tempfile.mkdtemp(prefix=".pad-repatch-", dir=outdir) if again else outdir
    cmd = patch_cmd(info, table_path, work)
    print("recognised %s: %s" % (title, " ".join(info["detect"])))
    made = None
    try:
        if log is None:
            r = subprocess.run(cmd)
        else:
            r = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW)
        if r.returncode == 0 and again and os.path.basename(out) != made_as:
            _rename_patch_files(work, made_as, os.path.basename(out))
        if r.returncode == 0:
            try:
                import vpxmerge
                made = vpxmerge.fingerprints(os.path.join(work, os.path.basename(out)))
            except Exception:
                made = None
        if r.returncode == 0 and again:
            try:
                keep_edits(table_path, out, os.path.join(work, os.path.basename(out)),
                           work, fits, log=log)
            except Exception as exc:                        # noqa: BLE001
                print("could not keep your own changes to %s (%s); the table is as it was. "
                      "To patch it afresh from the download, delete it and patch again."
                      % (os.path.basename(out), exc))
                return 1
    finally:
        if again:
            shutil.rmtree(work, ignore_errors=True)
    if r.returncode == 0 and card:
        padlaunch.remember_card(title, os.path.abspath(card))
        print("card for %s: %s" % (title, os.path.abspath(card)))
    if r.returncode == 0:
        b2s = copy_backglass(table_path, out)
        if b2s:
            print("backglass: %s" % b2s)
            if configure_cabinet:
                for line in cabinet_res(out):
                    print(line)
        remember_patch(out, table_path, title, made)
        if prepare_for_vpx:
            for line in prepare(out):
                print(line)
        print("open \"%s\" in Visual Pinball; the game starts with it when its card is known" % out)
    return r.returncode


def output_names(info):
    """The patched table's file name, then the names earlier releases of its
    map gave it (`output_was`). A table patched under an earlier name keeps
    that name: the player's library pairs the game with its path."""
    names = [info["output"]] if info.get("output") else []
    for name in info.get("output_was") or []:
        if name not in names:
            names.append(name)
    return names


def existing_output(info, directory):
    """The name this map's patched table already has in *directory*: its
    current output name first, then an earlier one. "" when none is there."""
    for name in output_names(info):
        if os.path.isfile(os.path.join(directory, name)):
            return name
    return ""


def _rename_patch_files(work, made_as, keep_as):
    """Move the patch the patcher wrote as `made_as` in the scratch folder
    `work`, and every file beside it with the same stem, to `keep_as`."""
    made_stem, keep_stem = made_as[:-4], keep_as[:-4]
    for f in os.listdir(work):
        if f == made_as or f.startswith(made_stem + "."):
            os.replace(os.path.join(work, f), os.path.join(work, keep_stem + f[len(made_stem):]))


def maps_json(info):
    """The map file itself, {} when it cannot be read."""
    try:
        with open(info["map"], encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, KeyError):
        return {}


def patch_cmd(info, table_path, outdir):
    """The patcher's command line for one map."""
    py = padlaunch.win_python() or sys.executable
    if info["kind"] == "shadow":
        return [py, os.path.join(HERE, "vpxshadow.py"), info["map"], table_path, outdir]
    cmd = [py, os.path.join(HERE, info["patcher"]), table_path, outdir]
    if info.get("patcher_takes_map"):
        cmd += ["--map", info["map"]]
    return cmd


#: the title a patched script was made for (as vpxsetup.GAMENAME_RES)
_TITLE_RES = (re.compile(r'^\s*Controller\.GameName\s*=\s*"([^"]+)"', re.M),
              re.compile(r'^\s*Const\s+cGameName\s*=\s*"([^"]+)"', re.M | re.I))


def script_title(text):
    """`turtles_pro` from a patched script; "" when it names none."""
    for rx in _TITLE_RES:
        m = rx.search(text or "")
        if m:
            return m.group(1)
    return ""


def _table_script(path):
    try:
        t = vpxfile.VpxTable(path)
    except (OSError, ValueError):
        return ""
    try:
        return t.script()
    finally:
        t.ole.close()


def patch_of_this(out_vpx, fits):
    """PAD-2027: whether the (PAD) table `out_vpx` is PAD's patch of the table
    these maps fit, made for one of them: its script names that title and
    still has the map's detect words. A player who shares a table he improved
    as a (PAD) file (Msaint30's TMNT with Glider: PAD's TMNT Pro patch with
    a glider he built in) has no record of the download it came from."""
    text = _table_script(out_vpx)
    by = dict(fits)
    info = by.get(script_title(text))
    low = text.lower()
    return bool(info and info["detect"] and all(w.lower() in low for w in info["detect"]))


#: PAD-1872: where Patch again keeps a hand-edited (PAD) table as it was,
#: under the tables folder (patched_in() lists only the folder's own files)
BACKUPS = "PAD backups"


def same_download(out_vpx, table_path):
    """Whether the (PAD) table `out_vpx` was patched from `table_path`: the
    patch record names it (remember_patch), or, for a table patched before
    the record, its name and version are the download's and it has most of
    the download's objects. Another download (a newer version of the table)
    is patched afresh, as before."""
    try:
        with open(patch_record_path(out_vpx), encoding="utf-8") as f:
            src = json.load(f).get("source") or ""
    except (OSError, ValueError, AttributeError):
        src = ""
    if src:
        return os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(table_path))
    try:
        o, e = vpxfile.VpxTable(table_path), vpxfile.VpxTable(out_vpx)
    except (OSError, ValueError):
        return False
    try:
        info = ("TableName", "TableVersion")
        if any(o.info.get(k) != e.info.get(k) for k in info):
            return False
        names = {o.item_info(d)[1].lower() for d in o.items}
        have = {e.item_info(d)[1].lower() for d in e.items}
        return bool(names) and len(names & have) >= 0.8 * len(names)
    finally:
        o.ole.close()
        e.ole.close()


def keep_edits(table_path, out, fresh, work, fits=None, *, log=None):
    """PAD-1872: put the fresh patch `fresh` (in the scratch folder `work`)
    in place of the (PAD) table `out`, keeping what the player changed in
    `out` by hand (vpxmerge). A table nobody edited is simply replaced, as
    Patch again always did; an edited one is first moved to BACKUPS, then
    rebuilt from it with PAD's new script and fixes. The script written
    beside the table stays the patch's own, the base the next merge tells
    the player's script changes from."""
    import vpxmerge

    side = out[:-4] + ".script.vbs"
    try:
        with open(side, encoding="utf-8", errors="replace", newline="") as f:
            base = f.read()
    except OSError:
        base = None
    try:
        with open(patch_record_path(out), encoding="utf-8") as f:
            rec = json.load(f)
        made = rec.get("items")
        rec_title = rec.get("title") or ""
    except (OSError, ValueError, AttributeError):
        made, rec_title = None, ""
    # PAD-2027: the table was patched for another title than the script and
    # record beside it say (a player's Pro copy at the Glider's name): the
    # base its changes are told from is that title's own patch, made afresh
    made_for = script_title(_table_script(out))
    by = dict(fits or [])
    if made_for in by and (script_title(base) != made_for or (rec_title and rec_title != made_for)):
        base, made = rebase(table_path, by[made_for], os.path.dirname(out), log=log)
        print("your table was patched as %s: its changes are kept on top of this patch" % made_for)
    p = vpxmerge.plan(table_path, out, fresh, base_script=base,
                      base_items=made if isinstance(made, dict) else None)
    if p["edits"]:
        keep = os.path.join(os.path.dirname(out), BACKUPS)
        os.makedirs(keep, exist_ok=True)
        old = os.path.join(keep, os.path.basename(out))
        os.replace(out, old)
        try:
            t = vpxmerge.write(old, out, p)
            ok = t.verify()
            t.ole.close()
        except Exception:
            if os.path.isfile(out):
                os.remove(out)
            os.replace(old, out)
            raise
        if not ok:
            os.remove(out)
            os.replace(old, out)
            raise RuntimeError("the merged table did not verify; your table is as it was")
        for ln in vpxmerge.report(p):
            print(ln)
        print("your table as it was is in %s" % os.path.join(BACKUPS, os.path.basename(out)))
    else:
        os.replace(fresh, out)
    for f in os.listdir(work):
        if f != os.path.basename(fresh):
            os.replace(os.path.join(work, f), os.path.join(os.path.dirname(out), f))


def rebase(table_path, info, outdir, *, log=None):
    """PAD-2027: (script, item fingerprints) of a fresh patch of
    `table_path` with the map `info`, made in a scratch folder: the base a
    table patched with that map is merged from. Raises when it fails."""
    import vpxmerge

    tmp = tempfile.mkdtemp(prefix=".pad-rebase-", dir=outdir)
    try:
        cmd = patch_cmd(info, table_path, tmp)
        if log is None:
            r = subprocess.run(cmd, stdout=subprocess.DEVNULL)
        else:
            r = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError("the patch it was made from could not be made again")
        name = [f for f in os.listdir(tmp) if f.lower().endswith(".vpx")][0]
        with open(os.path.join(tmp, name[:-4] + ".script.vbs"), encoding="utf-8",
                  errors="replace", newline="") as f:
            base = f.read()
        return base, vpxmerge.fingerprints(os.path.join(tmp, name))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def prepare(path):
    """Make the patched table at *path* ready to open in VPX itself, where it
    is. On Windows play_spike2 does this before every launch; on Linux
    nothing stands between VPX and the table, so `patch` does it once (and
    `padvpx prepare` does it again for a table patched before): this app's
    controller (padmigrate), the table's own score display hidden because the
    Stern LCD replaces it (scoredisplay), and the PADSPIKE2.vbs its script
    loads beside it. Returns report lines. Raises OSError when it can't be
    written."""
    import padmigrate
    import scoredisplay

    table = vpxfile.VpxTable(path)
    try:
        script = table.script()
    finally:
        table.ole.close()
    rep = padmigrate.controller_in_place(path, script)
    rep += scoredisplay.hide_in_place(path, script)
    helper = os.path.join(os.path.dirname(os.path.abspath(path)), padmigrate.HELPER)
    if padmigrate.HELPER.lower() in script.lower():
        ours = os.path.join(HERE, padmigrate.HELPER)
        with open(ours, "rb") as f:
            want = f.read()
        have = None
        if os.path.isfile(helper):
            with open(helper, "rb") as f:
                have = f.read()
        if have != want:
            shutil.copyfile(ours, helper)
            rep.append("%s %s beside it" % ("updated" if have is not None else "put", padmigrate.HELPER))
    return rep


def patch_record_path(out_vpx):
    """`<name> (PAD).patch.json` beside the patched table (PAD-939)."""
    return out_vpx[:-4] + ".patch.json"


def remember_patch(out_vpx, table_path, title, items=None):
    """PAD-939: which download a (PAD) table was patched from, so the tab's
    Patch again runs on it without asking for it once more. `items`
    (PAD-1868): the fingerprint of each object the patch wrote, so the next
    Patch again tells PAD's own objects from the player's. Never in the
    patch's way."""
    try:
        data = {"source": os.path.abspath(table_path), "title": title}
        if items is not None:
            data["items"] = items
        with open(patch_record_path(out_vpx), "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass


def cabinet_res(out_vpx, kit=None, mons=None):
    """PAD-1304: the patched table's <name>.res (the backglass on the screen
    the Visual Pinball tab's Cabinet row picked) and its B2S DMD, as the
    kit's cabinet settings say. Words for the log; never in the patch's way."""
    try:
        import padcabinet
        import padisplay
        kit = padlaunch.kit_load() if kit is None else kit
        mons = padisplay.monitors() if mons is None else mons
        return padcabinet.write_res(out_vpx, kit, mons, game_name=padcabinet.rom_name(out_vpx))
    except Exception as exc:                                # noqa: BLE001
        return ["backglass screen not set: %s" % exc]


def copy_backglass(table_path, out_vpx):
    """B2S finds a table's backglass by the .vpx name, so <name> (PAD).vpx
    never finds <name>.directb2s: copy it beside the patched table under the
    matching name. Looks beside the original, then beside the output; a
    backglass already at the target is the user's and is left alone. Returns
    the target, or None when there is no backglass to copy."""
    want = os.path.splitext(os.path.basename(table_path))[0].lower() + ".directb2s"
    dst = os.path.splitext(out_vpx)[0] + ".directb2s"
    if os.path.exists(dst):
        return dst
    here = os.path.dirname(os.path.abspath(table_path))
    for d in (here, os.path.dirname(os.path.abspath(out_vpx))):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if n.lower() == want:   # B2S files ship as .directb2s and .directb2S
                shutil.copy2(os.path.join(d, n), dst)
                return dst
    # a download whose one backglass has a name of its own, in its b2s folder
    # (PAD-926: The Beatles' b2s\The-Beatles-Original-2018) or beside the table
    # when the table is the folder's only one (a tables folder of several
    # would hand one table's backglass to another)
    found = []
    try:
        tables = [n for n in os.listdir(here)
                  if n.lower().endswith(".vpx") and not n.lower().endswith(" (pad).vpx")]
    except OSError:
        tables = []
    for d in ([here] if len(tables) == 1 else []) + [os.path.join(here, "b2s")]:
        try:
            found += [os.path.join(d, n) for n in os.listdir(d)
                      if n.lower().endswith(".directb2s") and not n.lower().endswith(" (pad).directb2s")]
        except OSError:
            continue
    if len(found) == 1:
        shutil.copy2(found[0], dst)
        return dst
    return None


def vpx_ini_path():
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "VPinballX", "VPinballX.ini")


def vpx_ini_get(keys, section="Player", path=None):
    """The values of `keys` in a section of Visual Pinball's ini, as written
    there (None for a key that has no line)."""
    path = path or vpx_ini_path()
    got = {k: None for k in keys}
    try:
        with open(path, encoding="utf-8-sig", errors="surrogateescape") as file:
            lines = file.read().split("\n")
    except OSError:
        return got
    in_sect = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            in_sect = s[1:-1].lower() == section.lower()
        elif in_sect and "=" in s:
            k, v = (part.strip() for part in s.split("=", 1))
            for want in keys:
                if k.lower() == want.lower():
                    got[want] = v
    return got


def vpx_ini_values(path):
    """Every `Key = Value` line of an ini, as {(section, key) in lower case:
    (section, key, value) as written}; {} when it can't be read."""
    values, section = {}, ""
    try:
        with open(path, encoding="utf-8-sig", errors="surrogateescape") as file:
            lines = file.read().split("\n")
    except OSError:
        return values
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1]
        elif section and "=" in s:
            k, v = (part.strip() for part in s.split("=", 1))
            values[(section.lower(), k.lower())] = (section, k, v)
    return values


def vpx_ini_set(keys, section="Player", path=None):
    """Set `keys` in a section of Visual Pinball's ini (`Key = Value` lines
    under `[Section]`), keeping everything else as it is. A value of None
    removes the key's line, as vpx_ini_get reports a key that has none."""
    path = path or vpx_ini_path()
    newline, encoding = "\n", "utf-8"
    try:
        with open(path, "rb") as file:
            raw = file.read()
        # Written back as it was found: VPX writes CRLF, and a BOM if it had one.
        newline = "\r\n" if b"\r\n" in raw else "\n"
        encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        lines = raw.decode("utf-8-sig", errors="surrogateescape").replace("\r\n", "\n").split("\n")
    except OSError:
        lines = []
    out, in_sect, seen, done = [], False, set(), False
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            if in_sect and not done:
                for k, v in keys.items():
                    if k not in seen and v is not None:
                        out.append("%s = %s" % (k, v))
                done = True
            in_sect = s[1:-1].lower() == section.lower()
            out.append(ln)
            continue
        if in_sect and "=" in s:
            k = s.split("=", 1)[0].strip()
            for want in keys:
                if k.lower() == want.lower():
                    ln = None if keys[want] is None else "%s = %s" % (want, keys[want])
                    seen.add(want)
        if ln is not None:
            out.append(ln)
    if not any(ln.strip().lower() == "[%s]" % section.lower() for ln in out):
        out += ["[%s]" % section]
        in_sect = True
    if in_sect and not done:
        for k, v in keys.items():
            if k not in seen and v is not None:
                out.append("%s = %s" % (k, v))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding=encoding, errors="surrogateescape", newline=newline) as file:
        file.write("\n".join(out))
    return path


# ------------------------------------------------------------- the runs ---

def platform_of(title):
    """What a title's map says it runs on: "spike2" unless it says (PAD-943)."""
    return (maps().get(title) or {}).get("platform") or "spike2"


def status():
    from native_session import configured_runtime

    kit = padlaunch.kit_load()
    print("kit file: %s" % padlaunch.KIT)
    print("runtime:", configured_runtime() or "not configured")
    print("library: %s" % (os.environ.get("PAD_VPX_LIBRARY") or kit.get("library") or "(none)"))
    cards = kit.get("cards") or {}
    for t in sorted(set(maps()) | set(cards)):
        c = padlaunch.card_for(t, platform_of(t))
        print("  %-18s %s" % (t, c or "no card"))
    try:
        import winreg
        from controller_id import PROGID
        k = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, PROGID + "\\CLSID")
        print("controller: registered (%s)" % winreg.QueryValue(k, None))
    except Exception:                                       # noqa: BLE001
        print("controller: open the SPIKE 2 VPX Setup window to register it")
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "patch":
        outdir = card = title = vpx_exe = None
        args = []
        i = 0
        while i < len(rest):
            if rest[i] == "--out" and i + 1 < len(rest):
                outdir = rest[i + 1]
                i += 2
            elif rest[i] == "--card" and i + 1 < len(rest):
                card = rest[i + 1]
                i += 2
            elif rest[i] == "--title" and i + 1 < len(rest):
                title = rest[i + 1]
                i += 2
            elif rest[i] == "--vpx-exe" and i + 1 < len(rest):
                vpx_exe = rest[i + 1]
                i += 2
            else:
                args.append(rest[i])
                i += 1
        if len(args) != 1:
            print(__doc__)
            return 2
        if vpx_exe and not Path(vpx_exe).is_file():
            print("Choose an existing player with --vpx-exe.", file=sys.stderr)
            return 2
        return patch(args[0], outdir, card, title, vpx_exe=vpx_exe,
                     prepare_for_vpx=sys.platform != "win32")
    if cmd == "prepare" and rest:
        for path in rest:
            try:
                lines = prepare(path)
            except (OSError, ValueError) as exc:
                print("%s: %s" % (path, exc))
                return 1
            print("%s: %s" % (os.path.basename(path), "; ".join(lines) or "ready, nothing to change"))
        return 0
    if cmd == "card":
        if len(rest) == 2:
            padlaunch.remember_card(rest[0], os.path.abspath(rest[1]))
            print("card for %s: %s" % (rest[0], os.path.abspath(rest[1])))
            return 0
        for t, c in sorted((padlaunch.kit_load().get("cards") or {}).items()):
            print("%-18s %s" % (t, c))
        return 0
    if cmd == "player":
        # Visual Pinball's own playfield window: borderless in windowed
        # mode, so it cannot be dragged, and 10.8 ignores WindowPosX/Y in
        # its ini - the controller moves it once when a table starts
        # (PAD-811, PAD-845: borderless, dragged to move, 16 px from an edge
        # to resize, double-click to fill the screen, in the table's
        # proportions, and remembered where it is left; `player frame on`
        # gives it a title bar instead)
        d = padlaunch.kit_load()
        if len(rest) == 2 and rest[0] == "frame" and rest[1] in ("on", "off"):
            d["player_frame"] = rest[1] == "on"
        elif len(rest) in (2, 3, 4) and all(v.lstrip("-").isdigit() for v in rest):
            vals = [int(v) for v in rest]
            d["player"] = {"x": vals[0], "y": vals[1]}
            if len(vals) >= 3:
                d["player"]["w"] = vals[2]          # the height follows the table's proportions
        elif rest and rest[0] == "monitor" and len(rest) == 2:
            d["player"] = {"monitor": int(rest[1])}
        elif rest and rest[0] == "off":
            d.pop("player", None)
        else:
            print(json.dumps(d.get("player", {}), indent=1) or "off")
            return 0
        padlaunch.kit_save(d)
        print("player window: %s, frame %s (applied when a table is next opened; a width scales"
              " the picture, its height follows the table's proportions)"
              % (json.dumps(d.get("player", "off")), "on" if d.get("player_frame") else "off"))
        return 0
    if cmd == "display":
        # the game window for every run, desktop and Visual Pinball alike
        # (PAD-811): padisplay.py's commands, applied live by the renderer
        return padisplay.main(rest)
    if cmd == "lcd":
        # where the game's LCD window goes: `padvpx lcd top` (on top, upper
        # middle of the main screen), `padvpx lcd monitor 2` (fills that
        # screen), `padvpx lcd 100 0 960 540`, `padvpx lcd off`. Since PAD-811
        # these are the display setting (padvpx display), borderless, which
        # the renderer applies live; the kit keeps only "on top".
        d = padlaunch.kit_load()
        mons = padisplay.monitors()
        if rest and rest[0] == "monitor" and len(rest) == 2:
            s = {"mode": "fullscreen", "monitor": int(rest[1]), "border": False}
        elif len(rest) == 4:
            x, y, w, h = (int(v) for v in rest)
            mon = next((m for m in mons if m["x"] <= x < m["x"] + m["w"]
                        and m["y"] <= y < m["y"] + m["h"]), mons[0])
            s = {"mode": "window", "monitor": mon["n"], "border": False,
                 "rx": x - mon["x"], "ry": y - mon["y"], "w": w, "h": h}
        elif rest and rest[0] == "top":
            from padcontroller import lcd_rect
            x, y, w, h = lcd_rect({}, [(m["x"], m["y"], m["x"] + m["w"], m["y"] + m["h"]) for m in mons])
            s = {"mode": "window", "monitor": 1, "border": False,
                 "rx": x - mons[0]["x"], "ry": y - mons[0]["y"], "w": w, "h": h}
        elif rest and rest[0] == "off":
            s = {"mode": "free"}
        else:
            print("game window: %s" % padisplay.describe(padisplay.load(), mons))
            return 0
        padisplay.save(s)
        d["lcd"] = {"topmost": s["mode"] != "free"}
        d["layout"] = ""                    # none of the tab's layouts now (PAD-1231)
        padlaunch.kit_save(d)
        print("game window: %s" % padisplay.describe(s, mons))
        return 0
    if cmd == "library" and len(rest) == 1:
        d = padlaunch.kit_load()
        d["library"] = os.path.abspath(rest[0])
        padlaunch.kit_save(d)
        print("library: %s" % d["library"])
        return 0
    if cmd == "status":
        return status()
    if cmd == "tables":
        for t, i in maps().items():
            print("%-18s %-7s %-40s %s" % (t, i["kind"], i["output"], ", ".join(i["detect"])))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
