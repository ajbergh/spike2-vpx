"""Rank saved, scanned and catalog evidence without changing any pairing."""

from pathlib import Path
import re

from spike2_vpx import community, platforms
from spike2_vpx.collection import family, words


def normalized(text):
    text = words(text.replace("&", " and ")).removeprefix("the ")
    return text.replace("limited edition", "le")


def contains(text, phrase):
    return bool(phrase) and f" {phrase} " in f" {text} "


def release_id(text):
    return normalized(re.sub(r"(?i)\s*\((?:vpmu|pad)\)$", "", text))


def aliases(game, key):
    names = {family(game.title), normalized(community.query_for(game))}
    title = platforms.machine(key).get("title", "")
    if title:
        names.add(normalized(re.split(r" \d+\.\d+|:", title)[0]))
    result = {family(name) for name in names if name}
    for name in list(result):
        if len(name.split()) >= 4:
            result.add("".join(word[0] for word in name.split()))
    return result


def local_match(game, key, item):
    if dif_base(game, item):
        return "Base filename"
    if item.rom and key:
        if item.rom == key:
            return "Set matches"
        if item.title == game.title or item.rom.split("_")[0] == key.split("_")[0]:
            return "Set mismatch"
        return ""
    if item.title == game.title:
        return item.evidence
    if item.rom or (item.title and family(item.title) != words(item.title)):
        return ""
    name = normalized(Path(item.path).stem)
    if any(contains(name, alias) for alias in aliases(game, key)):
        return "Name only"
    return ""


def dif_base(game, patch):
    """Only propose a recorded source when the patch basename agrees."""
    if not game or patch.kind != "DIF":
        return None
    stem = release_id(Path(patch.path).stem)
    originals = {Path(p) for p in (game.original_table, game.vpmu_original)
                 if p and release_id(Path(p).stem) == stem}
    if not stem or len(originals) != 1:
        return None
    return originals.pop()


def recommendations(game, key, rows, files):
    """Return (listing, evidence, associated local file) in descending confidence."""
    names = aliases(game, key)
    parts = words(game.title).split()
    edition = parts[-1] if parts else ""
    platform = platforms.machine(game.imported_set).get("platform", "spike2")
    system = platforms.data()[0][platform]
    local = {}
    for item in files:
        if Path(item.path).suffix.casefold() in (".vpx", ".dif"):
            local.setdefault(release_id(Path(item.path).stem), []).append(item)
    ranked = []
    for row in rows:
        if row.platform and row.platform != system:
            continue
        text = normalized(f"{row.context} {row.title}")
        exact = bool(key and row.rom == key and row.source in ("VPMU", "Patcher"))
        if not exact and not any(contains(text, name) for name in names):
            continue
        evidence, score = "Name only", 4
        if exact:
            evidence, score = "Set matches", 0
        elif key and row.rom and row.source in ("VPMU", "Patcher"):
            evidence, score = "Set mismatch", 6
        elif edition in ("pro", "le", "premium"):
            variants = set(text.split()).intersection(("pro", "le", "premium"))
            if edition in variants:
                evidence, score = "Edition listed", 2
            elif variants:
                evidence, score = "Other edition", 5
        stem = re.sub(r"(?i)\.(vpx|dif)$", "", row.title)
        hits = local.get(release_id(stem), []) if row.source not in ("VPMU", "VPS") else []
        if len(hits) == 1 and score < 5:
            hit = hits[0]
            if not (key and hit.rom and hit.rom != key):
                ranked.append((min(score, 1), row, "Local filename" if not exact else "Set + filename", hit))
                continue
        ranked.append((score, row, evidence, None))
    return [(row, label, item) for _, row, label, item in sorted(ranked, key=lambda entry: entry[0])]
