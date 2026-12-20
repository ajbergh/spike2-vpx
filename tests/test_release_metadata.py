import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_public_release_metadata():
    version = (ROOT / "VERSION").read_text(encoding="ascii").strip()
    assert version == "0.9.1"
    assert "-beta" not in version
    assert re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta([1-9][0-9]*)?)?", version)
    assert (ROOT / "Docs" / f"Release-Notes-{version}.md").is_file()
