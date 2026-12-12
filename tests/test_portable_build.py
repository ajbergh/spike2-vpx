"""Check the portable release gate without requiring a Windows compiler."""

import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest


@pytest.fixture
def packager(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools/vpmu"))
    import portable
    return portable


@pytest.mark.parametrize("failure", ["version", "changed", "extra", "smoke", None])
def test_portable_release_gate(packager, tmp_path, monkeypatch, failure):
    args = SimpleNamespace(output=tmp_path / "release" / "portable.zip", version="1.2.3-beta")

    def stage(args, folder):
        folder.mkdir()
        version = folder / "VERSION"
        version.write_text("1.0.0" if failure == "version" else args.version)
        (folder / "checksums.json").write_text(json.dumps({"VERSION": packager.digest(version)}))
        if failure == "changed":
            version.write_text(args.version + "\n")
        if failure == "extra":
            (folder / "unexpected").touch()

    def smoke(folder, profile):
        assert (folder / "VERSION").read_text() == args.version
        if failure == "smoke":
            raise ValueError("Startup failed")

    monkeypatch.setattr(packager, "stage", stage)
    monkeypatch.setattr(packager, "smoke", smoke)
    checksum = args.output.with_suffix(".zip.sha256")
    if failure:
        with pytest.raises(ValueError):
            packager.build(args)
        assert not args.output.exists() and not checksum.exists()
    else:
        packager.build(args)
        with ZipFile(args.output) as package:
            assert package.read("SPIKE2-VPX/VERSION").decode() == args.version
        assert checksum.read_text() == f"{packager.digest(args.output)}  portable.zip\n"
        with pytest.raises(FileExistsError):
            packager.build(args)
