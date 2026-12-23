"""Download and verify pinned release assets."""

import hashlib
import os
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from . import net

_CHUNK = 1024 * 1024

DOWNLOAD_TIMEOUT = 60


@dataclass(frozen=True)
class Payload:
    key: str
    filename: str
    release_tag: str
    sha256: str
    size: int
    version: str


def asset_url(payload: Payload, repo: str) -> str:
    """Build the direct release download URL from the tag and asset filename."""
    return "https://github.com/%s/releases/download/%s/%s" % (
        repo, payload.release_tag, payload.filename)


def file_sha256(path: str, progress: Optional[Callable[[int], None]] = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(_CHUNK)
            if not block:
                break
            h.update(block)
            if progress:
                progress(len(block))
    return h.hexdigest()


def verify(path: str, payload: Payload) -> Tuple[bool, str]:
    """``(ok, why not)`` for a file on disk.

    Size first: a truncated download, an antivirus that replaced the file with
    a stub, and a proxy's HTML error page are all wrong SIZES, and saying so
    costs no hashing at all.  Then the hash, which is the actual promise."""
    if not os.path.exists(path):
        return False, "not downloaded yet"
    actual_size = os.path.getsize(path)
    if actual_size != payload.size:
        return False, ("wrong size: %d bytes, expected %d (a blocked download "
                       "often lands as an error page)"
                       % (actual_size, payload.size))
    got = file_sha256(path)
    if got != payload.sha256:
        return False, ("checksum does not match what we built (%s..., expected "
                       "%s...)" % (got[:12], payload.sha256[:12]))
    return True, ""


def download(payload: Payload, dest: str, *, repo: str,
             progress: Optional[Callable[[int, int], None]] = None,
             opener: Optional[Callable] = None) -> str:
    """Fetch one payload from *repo*'s release into *dest* and return that path.

    Writes ``<dest>.part`` and renames only after :func:`verify` passes, so a
    failed or tampered download leaves NOTHING that a later run could mistake
    for the real thing.  Raises ``RuntimeError`` with a sentence a user can act
    on - which is the whole point of this function having its own error text
    rather than letting a urllib exception reach the log."""
    url = asset_url(payload, repo)
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    part = dest + ".part"
    do_open = opener or net.urlopen
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "pad-payloads"})
        with do_open(req, timeout=DOWNLOAD_TIMEOUT) as resp, \
                open(part, "wb") as out:
            done = 0
            while True:
                block = resp.read(_CHUNK)
                if not block:
                    break
                if done + len(block) > payload.size:
                    # The pinned size is exact. Stop before a wrong or hostile response fills the disk.
                    raise ValueError("the server sent more than the expected %d bytes" % payload.size)
                out.write(block)
                done += len(block)
                if progress:
                    progress(done, payload.size)
    except Exception as exc:                                   # noqa: BLE001
        _unlink(part)
        raise RuntimeError(
            "could not download %s: %s\n"
            "If this machine is behind a firewall, %s and "
            "objects.githubusercontent.com need to be reachable on 443 — or "
            "download the file on another machine and use \"Install from "
            "file\"." % (payload.filename, exc, "github.com")) from exc

    ok, why = verify(part, payload)
    if not ok:
        _unlink(part)
        raise RuntimeError(
            "%s downloaded but %s. Antivirus or a proxy may have altered it; "
            "try again, or download it on another machine and use \"Install "
            "from file\"." % (payload.filename, why))
    os.replace(part, dest)
    return dest


def _unlink(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
