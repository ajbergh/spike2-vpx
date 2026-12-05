"""Compare a card-derived native profile with UnSpike's pinned roms.ini entry.

UnSpike's 28 profiles are cross-checks for the values the app derives from the
card, not a whitelist. Run this on the bench for each card build that matches a
roms.ini entry, and record the result before marking the build as tested.

    python tools/native-engine/check_card_profile.py --runtime C:\\work\\spike2-native ^
        --card D:\\Cards\\godzilla.raw [--title godzilla_le] [--reference godzilla_le-1.16.0] [--md5 HEX]

Exit status: 0 when every compared field matches, 1 when a field differs,
2 when no reference applies or the profile can't be derived.
"""
import argparse
from hashlib import md5
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
ROMS_INI = Path(__file__).with_name("unspike-roms.ini")
REFERENCE_REVISION = "5593939cc09480655f437fb255fef1cc3a5e1734"

#: Addresses compare as numbers, because the two sides pad them differently.
ADDRESS_KEYS = ("PAD_NB_OBJS", "PAD_VAL_MOD", "PAD_VAL_AUD")
#: Node lists compare as sets. 0 means "no node".
NODE_SET_KEYS = ("PAD_NB_SILENT", "PAD_NB_SILENT_FF")
#: The switch roles the card derivation supplies for boot.
BOOT_SWITCH_ROLES = ("interlock", "trough")


def load_reference(path=ROMS_INI):
    """Return ({common env}, {profile id: entry}) from a roms.ini file."""
    sections, current = {}, None
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1], {})
            continue
        if current is None or "=" not in line:
            raise ValueError(f"Unexpected roms.ini line: {raw}")
        key, value = line.split("=", 1)
        current[key.strip()] = value.strip()
    common = _env(sections.pop("_common", {}).get("env", ""))
    builds = {}
    for name, fields in sections.items():
        builds[name] = {
            "id": name,
            "title": fields.get("title", name),
            "size": int(fields["size"]),
            "md5": fields["md5"].lower(),
            "game": fields["game"],
            "root_part": int(fields["root_part"]),
            "boot_part": int(fields.get("boot_part") or 0),
            "games_part": int(fields["games_part"]),
            "env": _env(fields.get("env", "")),
            "nodes": _reference_nodes(fields.get("nodes", "")),
            "switches": _switch_roles(fields.get("switches", "")),
        }
    return common, builds


def _env(text):
    return dict(item.split("=", 1) for item in text.split("|") if item)


def _reference_nodes(text):
    nodes = set()
    for item in filter(None, text.split(";")):
        fields = item.split(":")
        if len(fields) != 6:
            raise ValueError(f"Unexpected roms.ini node entry: {item}")
        nid, kind, part, variant, firmware, partno = fields
        nodes.add((int(nid), kind, int(part, 0), int(variant, 0), int(firmware, 0), int(partno)))
    return frozenset(nodes)


def derived_nodes(text):
    """Parse the node_ident.txt lines nbdir.emit writes into roms.ini tuples."""
    nodes = set()
    for line in text.splitlines():
        if not line.startswith("node="):
            continue
        fields = dict(re.findall(r"(\w+)=(\S+)", line.split(" name=", 1)[0]))
        nodes.add((int(fields["node"]), fields["type"], int(fields["part"], 0), int(fields["variant"], 0),
                   int(fields["fw"], 0), int(fields["partno"])))
    return frozenset(nodes)


def _switch_ids(text):
    ids = set()
    for item in re.split(r"[+]", text):
        if "-" in item:
            first, last = map(int, item.split("-", 1))
            ids.update(range(first, last + 1))
        elif item:
            ids.add(int(item))
    return frozenset(ids)


def _switch_roles(text):
    return {key: _switch_ids(value) for key, value in
            (item.split("=", 1) for item in text.split(",") if "=" in item)}


def _node_set(value):
    if value is None:
        return None
    return frozenset(int(item) for item in value.split(",") if item) - {0}


def _address(value):
    return None if value is None else int(value, 16)


def find_reference(builds, size, image_md5):
    return next((build for build in builds.values()
                 if (build["size"], build["md5"]) == (size, (image_md5 or "").lower())), None)


def compare(profile, reference):
    """Return rows of (field, status, derived, reference).

    status is "match", "differ", "not derived", "not in reference", or
    "detail" (one board of a node list that differs). Only "differ" means the
    derivation disagrees with the reference.
    """
    rows = []

    def add(field, derived, expected, shown=None):
        if expected is None:
            status = "match" if derived is None else "not in reference"
        elif derived is None:
            status = "not derived"
        else:
            status = "match" if derived == expected else "differ"
        show = shown or (lambda value: "-" if value is None else str(value))
        rows.append((field, status, show(derived), show(expected)))

    add("game", profile.game, reference["game"])
    add("game_path", profile.game_path.rsplit("/", 1)[-1], reference["game"])
    add("root_part", profile.root_part, reference["root_part"])
    add("boot_part", profile.boot_part, reference["boot_part"] or None)
    add("games_part", profile.games_part, reference["games_part"])
    env, expected_env = profile.env, reference["env"]
    add("PAD_GAME", env.get("PAD_GAME"), expected_env.get("PAD_GAME"))
    for key in ADDRESS_KEYS:
        add(key, _address(env.get(key)), _address(expected_env.get(key)),
            lambda value: "-" if value is None else f"0x{value:x}")
    for key in NODE_SET_KEYS:
        add(key, _node_set(env.get(key)), _node_set(expected_env.get(key)),
            lambda value: "-" if value is None else ",".join(map(str, sorted(value))) or "none")
    for key in sorted(expected_env.keys() - {"PAD_GAME", *ADDRESS_KEYS, *NODE_SET_KEYS}):
        add(key, env.get(key), expected_env[key])
    if reference["nodes"]:
        derived = derived_nodes(profile.node_identities) if profile.node_identities else None
        add("nodes", derived, reference["nodes"],
            lambda value: "-" if value is None else f"{len(value)} boards")
        if derived and derived != reference["nodes"]:
            for nid in sorted({node[0] for node in derived ^ reference["nodes"]}):
                ours = next((node for node in derived if node[0] == nid), None)
                theirs = next((node for node in reference["nodes"] if node[0] == nid), None)
                rows.append((f"node {nid}", "detail", _node_text(ours), _node_text(theirs)))
    derived_roles = _switch_roles(profile.boot_switches)
    for role in BOOT_SWITCH_ROLES:
        add(f"switches.{role}", derived_roles.get(role), reference["switches"].get(role),
            lambda value: "-" if value is None else "+".join(map(str, sorted(value))))
    return rows


def _node_text(node):
    if node is None:
        return "-"
    nid, kind, part, variant, firmware, partno = node
    return f"{nid}:{kind}:0x{part:08x}:0x{variant:02x}:0x{firmware:06x}:{partno}"


def common_env_differences(common):
    """Keys whose value in the launcher's common env differs from roms.ini's _common."""
    import native_card

    return {key: (native_card.COMMON_ENV.get(key), value) for key, value in common.items()
            if native_card.COMMON_ENV.get(key) != value}


def _image_md5(card):
    digest = md5(usedforsecurity=False)
    total, done = card.stat().st_size, 0
    with card.open("rb") as stream:
        while chunk := stream.read(16 * 1024 * 1024):
            digest.update(chunk)
            done += len(chunk)
            print(f"\rHashing card image {done * 100 // total}%", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)
    return digest.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runtime", type=Path, required=True, help="Staged native engine folder")
    parser.add_argument("--card", type=Path, required=True, help="SPIKE 2 card image (.raw)")
    parser.add_argument("--title", help="Table map title. Defaults to the reference's game")
    parser.add_argument("--reference", help="roms.ini profile id. Defaults to the entry matching size and MD5")
    parser.add_argument("--md5", help="Card image MD5, to skip hashing the image")
    parser.add_argument("--roms-ini", type=Path, default=ROMS_INI, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(ROOT / "tools" / "spike2_emu" / "vpx"))
    import native_card

    common, builds = load_reference(args.roms_ini)
    card = args.card.resolve(strict=True)
    size = card.stat().st_size
    if args.reference:
        reference = builds.get(args.reference)
        if reference is None:
            print(f"No roms.ini profile is named {args.reference}.", file=sys.stderr)
            return 2
        if args.md5 and (reference["size"], reference["md5"]) != (size, args.md5.lower()):
            print(f"Note: this card's size and MD5 don't match {reference['id']}. "
                  "Comparing anyway, so differences are expected.")
    else:
        reference = find_reference(builds, size, args.md5 or _image_md5(card))
        if reference is None:
            print("This card build isn't in the pinned roms.ini. There is no reference to compare with.")
            return 2
    title = args.title or reference["game"]
    try:
        profile = native_card.derive_profile(args.runtime, card, title)
    except ValueError as exc:
        print(f"Profile derivation failed: {exc}", file=sys.stderr)
        return 2
    profile_rows = compare(profile, reference)
    print(f"Card {card}")
    print(f"Reference {reference['id']} ({reference['title']}) from UnSpike {REFERENCE_REVISION[:7]}")
    print(f"Game ELF SHA-256 {profile.elf_sha256}")
    width = max(len(row[0]) for row in profile_rows)
    for field, status, derived, expected in profile_rows:
        print(f"{field:<{width}}  {status:<16}  derived {derived}  reference {expected}")
    for key, (ours, theirs) in common_env_differences(common).items():
        profile_rows.append((key, "differ", ours, theirs))
        print(f"common {key}: launcher {ours or '-'}  reference {theirs}")
    differ = [row for row in profile_rows if row[1] == "differ"]
    print("Result: " + ("matches the reference" if not differ else f"{len(differ)} field(s) differ"))
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
