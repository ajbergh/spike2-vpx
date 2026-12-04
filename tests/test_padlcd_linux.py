"""Exercise padlcdstream.h loopback TCP streaming and file fallback on Linux."""

from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest


RIG = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu"
PADLCD_FRAME_WIDTH = 640
PADLCD_FRAME_HEIGHT = 360
PADLCD_FRAME_BYTES = PADLCD_FRAME_WIDTH * PADLCD_FRAME_HEIGHT * 3
PADLCD_FRAME_MAGIC = 0x31424752444150
PACKET_BYTES = 16 + PADLCD_FRAME_BYTES


HARNESS = r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "padlcdstream.h"

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    const char *path = argv[1];
    const char *transport = argc > 2 ? argv[2] : "";
    struct padlcd_stream s;
    if (!padlcd_stream_start(&s, path, transport)) {
        fprintf(stderr, "start failed\n");
        return 3;
    }
    printf("READY %u\n", (unsigned)s.port);
    fflush(stdout);

    unsigned char *rgba = calloc((size_t)PADLCD_FRAME_WIDTH * PADLCD_FRAME_HEIGHT * 4, 1);
    if (!rgba) return 4;

    char line[128];
    while (fgets(line, sizeof line, stdin)) {
        unsigned long long seq = 0;
        unsigned int r = 0, g = 0, b = 0;
        if (sscanf(line, "FRAME %llu %u %u %u", &seq, &r, &g, &b) == 4) {
            /* Fill the GL bottom row, which becomes the last row in the RGB packet. */
            for (int x = 0; x < PADLCD_FRAME_WIDTH; ++x) {
                rgba[x * 4 + 0] = (unsigned char)r;
                rgba[x * 4 + 1] = (unsigned char)g;
                rgba[x * 4 + 2] = (unsigned char)b;
                rgba[x * 4 + 3] = 255;
            }
            padlcd_stream_publish_rgba(&s, rgba, PADLCD_FRAME_WIDTH, PADLCD_FRAME_HEIGHT, (uint64_t)seq);
            printf("OK %llu\n", seq);
            fflush(stdout);
        } else if (strncmp(line, "QUIT", 4) == 0) {
            break;
        }
    }
    padlcd_stream_stop(&s);
    free(rgba);
    printf("STOPPED\n");
    fflush(stdout);
    return 0;
}
"""


def _recv_exact(sock, count):
    chunks = []
    got = 0
    while got < count:
        chunk = sock.recv(count - got)
        if not chunk:
            raise EOFError("Socket closed before complete frame arrived")
        chunks.append(chunk)
        got += len(chunk)
    return b"".join(chunks)


@unittest.skipUnless(sys.platform == "linux" and shutil.which("gcc"),
                     "Requires Linux and gcc to compile padlcdstream.h")
class PadLcdStreamLinuxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = TemporaryDirectory(prefix="padlcd-linux-")
        src = Path(cls._tmpdir.name) / "harness.c"
        cls.exe = Path(cls._tmpdir.name) / "harness"
        src.write_text(HARNESS, encoding="utf-8")
        subprocess.run(
            ["gcc", "-std=gnu17", "-O2", "-Wall", "-Werror", "-I", str(RIG),
             "-o", str(cls.exe), str(src), "-pthread"],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmpdir.cleanup()

    def _wait_file_seq(self, path, expected_seq, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if path.is_file() and path.stat().st_size == PACKET_BYTES:
                data = path.read_bytes()
                magic, seq = struct.unpack_from("<QQ", data, 0)
                if magic == PADLCD_FRAME_MAGIC and seq == expected_seq:
                    return data
            time.sleep(0.01)
        self.fail(f"Timed out waiting for file frame seq {expected_seq}")

    def test_tcp_streaming_skips_file_writes_and_falls_back_on_disconnect(self):
        with TemporaryDirectory() as folder:
            lcd_path = Path(folder) / "lcd.rgb"
            port_path = Path(folder) / "lcd.rgb.port"
            with subprocess.Popen(
                [str(self.exe), str(lcd_path), "auto"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True,
            ) as proc:
                try:
                    ready = proc.stdout.readline().strip()
                    self.assertTrue(ready.startswith("READY "), ready)
                    port = int(ready.split()[1])
                    self.assertGreater(port, 0)
                    self.assertEqual(int(port_path.read_text(encoding="ascii").strip()), port)

                    # Before any TCP client attaches, frames publish via file fallback.
                    proc.stdin.write("FRAME 10 11 22 33\n")
                    proc.stdin.flush()
                    self.assertEqual(proc.stdout.readline().strip(), "OK 10")
                    file_data = self._wait_file_seq(lcd_path, 10)
                    # sy = height - 1 - y, so GL y=0 lands at RGB y = HEIGHT - 1.
                    bottom_offset = 16 + (PADLCD_FRAME_HEIGHT - 1) * PADLCD_FRAME_WIDTH * 3
                    self.assertEqual(file_data[bottom_offset:bottom_offset + 3], bytes([11, 22, 33]))

                    # Connect TCP client: should immediately receive latest buffered frame (seq 10).
                    with socket.create_connection(("127.0.0.1", port), timeout=2.0) as client:
                        client.settimeout(2.0)
                        pkt10 = _recv_exact(client, PACKET_BYTES)
                        self.assertEqual(struct.unpack_from("<QQ", pkt10, 0), (PADLCD_FRAME_MAGIC, 10))

                        # While TCP client is connected, seq 20 streams over TCP without rewriting lcd.rgb.
                        proc.stdin.write("FRAME 20 44 55 66\n")
                        proc.stdin.flush()
                        self.assertEqual(proc.stdout.readline().strip(), "OK 20")
                        pkt20 = _recv_exact(client, PACKET_BYTES)
                        self.assertEqual(struct.unpack_from("<QQ", pkt20, 0), (PADLCD_FRAME_MAGIC, 20))
                        self.assertEqual(pkt20[bottom_offset:bottom_offset + 3], bytes([44, 55, 66]))
                        # File should still contain seq 10 (no /dev/shm rewrite while TCP active).
                        self.assertEqual(struct.unpack_from("<QQ", lcd_path.read_bytes(), 0)[1], 10)

                    # Disconnect publishes the latest frame even when capture is idle.
                    self._wait_file_seq(lcd_path, 20)
                    proc.stdin.write("FRAME 30 77 88 99\n")
                    proc.stdin.flush()
                    self.assertEqual(proc.stdout.readline().strip(), "OK 30")
                    self._wait_file_seq(lcd_path, 30)

                    proc.stdin.write("QUIT\n")
                    proc.stdin.flush()
                    self.assertEqual(proc.stdout.readline().strip(), "STOPPED")
                    self.assertEqual(proc.wait(timeout=2), 0)
                    self.assertFalse(port_path.exists())
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()

    def test_file_transport_override_skips_tcp_listener(self):
        with TemporaryDirectory() as folder:
            lcd_path = Path(folder) / "lcd.rgb"
            port_path = Path(folder) / "lcd.rgb.port"
            with subprocess.Popen(
                [str(self.exe), str(lcd_path), "file"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True,
            ) as proc:
                try:
                    self.assertEqual(proc.stdout.readline().strip(), "READY 0")
                    self.assertFalse(port_path.exists())
                    proc.stdin.write("FRAME 42 1 2 3\n")
                    proc.stdin.flush()
                    self.assertEqual(proc.stdout.readline().strip(), "OK 42")
                    self._wait_file_seq(lcd_path, 42)
                    proc.stdin.write("QUIT\n")
                    proc.stdin.flush()
                    self.assertEqual(proc.stdout.readline().strip(), "STOPPED")
                    self.assertEqual(proc.wait(timeout=2), 0)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
