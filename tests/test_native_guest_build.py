import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "prepare_guest_sysroot", ROOT / "tools" / "native-engine" / "prepare_guest_sysroot.py"
)
guest = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guest)


def package(files):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for name, contents in files:
            member = tarfile.TarInfo(f"./lib/arm-linux-gnueabihf/{name}")
            member.size = len(contents)
            archive.addfile(member, io.BytesIO(contents))
    payload = data.getvalue()
    header = f"{'data.tar.gz/':<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(payload):<10}`\n".encode()
    return b"!<arch>\n" + header + payload


def test_extracts_only_verified_named_libraries(tmp_path):
    deb = package([("libc-2.19.so", b"libc"), ("unrelated", b"ignored")])
    digest = hashlib.sha256(deb).hexdigest()
    guest.extract_libraries(deb, digest, {"libc-2.19.so": "libc.so.6"}, tmp_path)
    assert (tmp_path / "libc.so.6").read_bytes() == b"libc"
    assert not (tmp_path / "unrelated").exists()
    with pytest.raises(ValueError, match="SHA-256"):
        guest.extract_libraries(deb, "0" * 64, {"libc-2.19.so": "libc.so.6"}, tmp_path)
    with pytest.raises(ValueError, match="Missing"):
        guest.extract_libraries(deb, digest, {"libdl-2.19.so": "libdl.so.2"}, tmp_path)


@pytest.mark.skipif(os.name != "nt", reason="Installer builder requires PowerShell on Windows")
@pytest.mark.parametrize("stale", ["source", "shim", "none"])
def test_installer_rejects_stale_guest(tmp_path, stale):
    shim = tmp_path / "runtime" / "guest" / "lib" / "hwshim.so"
    shim.parent.mkdir(parents=True)
    shim.write_bytes(b"shim")
    sources = ("hwshim.c", "alsastub.c", "gststub.c", "gstvid.c", "padvid.h")
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "patch": digest(ROOT / "tools" / "native-engine" / "unspike.patch"),
        "guest_sources": {name: digest(ROOT / "tools" / "spike2_emu" / name) for name in sources},
        "files": {"runtime/guest/lib/hwshim.so": digest(shim)},
    }
    if stale == "source":
        manifest["guest_sources"]["hwshim.c"] = "0" * 64
    elif stale == "shim":
        shim.write_bytes(b"altered")
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    env = os.environ.copy()
    env["PSModulePath"] = str(Path(os.environ["SYSTEMROOT"]) / "System32" / "WindowsPowerShell" / "v1.0" / "Modules")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-File", str(ROOT / "installer" / "build_spike2_vpx.ps1"),
         "-NativeEngineDir", str(tmp_path), "-InnoSetupPath", str(tmp_path / "missing.exe")],
        capture_output=True, text=True, env=env,
    )
    assert result.returncode != 0
    expected = {"source": "guest source hwshim.c", "shim": "shim failed manifest verification",
                "none": "Set -InnoSetupPath"}
    assert expected[stale] in result.stderr


@pytest.mark.skipif(not os.environ.get("SPIKE2_NATIVE_TEST_RUNTIME"), reason="No built native runtime")
def test_built_guest_shim_matches_checkout():
    runtime = Path(os.environ["SPIKE2_NATIVE_TEST_RUNTIME"])
    manifest = json.loads((runtime / "manifest.json").read_text(encoding="utf-8-sig"))
    shim = (runtime / "runtime" / "guest" / "lib" / "hwshim.so").read_bytes()
    assert shim[:6] == b"\x7fELF\x01\x01"
    assert int.from_bytes(shim[18:20], "little") == 40
    assert int.from_bytes(shim[36:40], "little") & 0x400
    assert hashlib.sha256(shim).hexdigest() == manifest["files"]["runtime/guest/lib/hwshim.so"]
    for name in ("hwshim.c", "alsastub.c", "gststub.c", "gstvid.c", "padvid.h"):
        data = (ROOT / "tools" / "spike2_emu" / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == manifest["guest_sources"][name]
