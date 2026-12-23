"""Pinned downloads must be bounded, verified and published atomically."""

from hashlib import sha256
from pathlib import Path

import pytest

from spike2_vpx import payloads

CHUNK = payloads._CHUNK


class Response:
    """Serve ``total`` bytes and count what the client actually pulled."""

    def __init__(self, content=None, total=None):
        self.content, self.total, self.served = content, total, 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, count):
        remaining = (len(self.content) if self.content is not None else self.total) - self.served
        count = min(count, remaining)
        block = self.content[self.served:self.served + count] if self.content is not None else b"\0" * count
        self.served += count
        return block


def payload(content):
    return payloads.Payload("T", "test.zip", "v1", sha256(content).hexdigest(), len(content), "1")


def download(item, response, dest):
    return payloads.download(item, str(dest), repo="owner/repo", opener=lambda *_args, **_kw: response)


def test_verified_download_replaces_the_destination_only_after_it_checks_out(tmp_path):
    content = bytes(range(256)) * 9000
    dest = tmp_path / "downloads" / "test.zip"
    assert Path(download(payload(content), Response(content), dest)) == dest
    assert dest.read_bytes() == content
    assert [p.name for p in dest.parent.iterdir()] == ["test.zip"]


def test_an_oversized_response_is_cut_off_early_and_leaves_nothing(tmp_path):
    content = b"x" * (CHUNK // 2)
    response = Response(total=64 * CHUNK)  # A wrong or hostile server that never stops.
    dest = tmp_path / "test.zip"
    dest.write_bytes(b"previous verified copy")
    with pytest.raises(RuntimeError, match="more than the expected"):
        download(payload(content), response, dest)
    assert response.served <= 2 * CHUNK
    assert dest.read_bytes() == b"previous verified copy"
    assert [p.name for p in tmp_path.iterdir()] == ["test.zip"]


@pytest.mark.parametrize("served", ["short", "altered"])
def test_truncated_or_altered_downloads_are_rejected(tmp_path, served):
    content = bytes(range(256)) * 100
    bad = content[:-1] if served == "short" else content[:-1] + b"\x00"
    dest = tmp_path / "test.zip"
    with pytest.raises(RuntimeError, match="wrong size|checksum"):
        download(payload(content), Response(bad), dest)
    assert list(tmp_path.iterdir()) == []
