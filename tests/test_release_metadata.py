import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_public_release_metadata():
    version = (ROOT / "VERSION").read_text(encoding="ascii").strip()
    assert version == "1.2.0"
    assert re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta([1-9][0-9]*)?)?", version)
    notes = ROOT / "Docs" / f"Release-Notes-{version}.md"
    assert notes.is_file()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    guide = (ROOT / "Docs" / "User-Guide.md").read_text(encoding="utf-8")
    assert f"[Release notes](Docs/Release-Notes-{version}.md)" in readme
    assert f"(Release-Notes-{version}.md)" in guide
    installer = f"SPIKE2-VPX-Setup-{version}-x64.exe"
    base = f"https://github.com/ajbergh/spike2-vpx/releases/download/v{version}/{installer}"
    assert f"[Windows x64 installer]({base})" in readme
    assert f"[Windows x64 installer SHA-256]({base}.sha256)" in readme
    assert f"[Windows x64 installer]({base})" in notes.read_text(encoding="utf-8")
