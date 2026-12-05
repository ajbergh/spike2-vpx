"""Tests for batched WSL path/account launch helpers and the Windows Spike2LCD plugin."""

from concurrent.futures import ThreadPoolExecutor
import ctypes
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
RIG = ROOT / "tools" / "spike2_emu"
VPX = RIG / "vpx"
for folder in (str(RIG), str(VPX)):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import padlaunch  # noqa: E402
import padpath  # noqa: E402


PADLCD_FRAME_WIDTH = 640
PADLCD_FRAME_HEIGHT = 360
PADLCD_FRAME_BYTES = PADLCD_FRAME_WIDTH * PADLCD_FRAME_HEIGHT * 3
PADLCD_FRAME_MAGIC = 0x31424752444150


class WslLaunchBatchingTest(unittest.TestCase):
    def setUp(self):
        self._saved_cache = dict(padpath._WIN_CACHE)
        self._saved_account = dict(padlaunch._ACCOUNT)
        padpath._WIN_CACHE.clear()
        padlaunch._ACCOUNT.clear()

    def tearDown(self):
        padpath._WIN_CACHE.clear()
        padpath._WIN_CACHE.update(self._saved_cache)
        padlaunch._ACCOUNT.clear()
        padlaunch._ACCOUNT.update(self._saved_account)

    def test_to_wsl_many_batches_distinct_folders_in_one_wsl_call(self):
        paths = [
            r"C:\Games\Spike 2\godzilla_le.raw",
            r"D:\App Data\board",
            r"E:\Python 313\python.exe",
            r"C:\Games\Spike 2\jaws_le.raw",
        ]
        reply = "=/mnt/c/Games/Spike 2\n=/mnt/d/App Data\n=/mnt/e/Python 313\n"
        with patch.object(padpath, "_wsl", return_value=reply) as wsl:
            result = padpath.to_wsl_many(paths, "SPIKE2-VPX")
            # Second call hits cache with zero extra wsl.exe invocations.
            cached = padpath.to_wsl_many(paths, "SPIKE2-VPX")

        self.assertEqual(wsl.call_count, 1)
        self.assertEqual(result, [
            "/mnt/c/Games/Spike 2/godzilla_le.raw",
            "/mnt/d/App Data/board",
            "/mnt/e/Python 313/python.exe",
            "/mnt/c/Games/Spike 2/jaws_le.raw",
        ])
        self.assertEqual(cached, result)

    def test_to_wsl_many_falls_back_when_wsl_does_not_answer(self):
        paths = [r"C:\Rig\card.raw", r"D:\Cache\imports"]
        with patch.object(padpath, "_wsl", return_value=None):
            result = padpath.to_wsl_many(paths, "SPIKE2-VPX")
        self.assertEqual(result, ["/mnt/c/Rig/card.raw", "/mnt/d/Cache/imports"])

    def test_batch_preserves_unicode_whitespace_in_card_folders(self):
        folder = "C:\\Game\u2028Images\u00a0"
        paths = [folder + r"\jaws.raw", r"D:\Cache\imports"]
        reply = "=/mnt/c/Game\u2028Images\u00a0\n=/mnt/d/Cache\n".encode()
        with patch.object(padpath.subprocess, "run", return_value=Mock(returncode=0, stdout=reply)) as run:
            self.assertEqual(padpath.to_wsl_many(paths, "SPIKE2-VPX"), [
                "/mnt/c/Game\u2028Images\u00a0/jaws.raw", "/mnt/d/Cache/imports",
            ])
        run.assert_called_once()

    def test_launch_warms_full_paths_for_direct_mounts(self):
        with patch.object(padlaunch.sys, "platform", "win32"), \
                patch.object(padlaunch, "BOARD", r"C:\Games\rig-board"), \
                patch.object(padlaunch, "win_python", return_value=None), \
                patch.object(padlaunch, "cache_on", return_value=False), \
                patch.object(padpath, "_wsl", return_value="=/run/board\n=/mnt/d/Images/jaws.raw") as wsl:
            launch = Mock(game_dir=None, card=r"D:\Images\jaws.raw", distro="SPIKE2-VPX")
            padlaunch.Launch._warm_paths(launch)
            self.assertEqual(padpath.to_wsl(padlaunch.BOARD, launch.distro), "/run/board")
        wsl.assert_called_once()
        self.assertEqual(wsl.call_args.args[0][-2:], [r"C:\Games\rig-board", r"D:\Images\jaws.raw"])

    def test_folder_shortcut_leaves_exact_conversion_available(self):
        path = r"C:\Games\external"
        with patch.object(padpath, "_wsl", side_effect=["/mnt/c/Games", "/mnt/external"]) as wsl:
            self.assertEqual(padpath.to_wsl_many([path]), ["/mnt/c/Games/external"])
            self.assertEqual(padpath.to_wsl(path), "/mnt/external")
        self.assertEqual(wsl.call_count, 2)

    def test_launch_path_warmup_leaves_failed_conversions_for_later(self):
        board = r"C:\Games\rig-board"
        paths = [board, r"D:\Images\jaws.raw"]
        with patch.object(padpath, "_wsl", side_effect=[None, None, "/windows/c/Games/rig-board"]) as wsl:
            padpath.warm_wsl_paths(paths, "SPIKE2-VPX")
            self.assertEqual(wsl.call_count, 1)
            self.assertEqual(padpath.to_wsl(board, "SPIKE2-VPX"), "/mnt/c/Games/rig-board")
            self.assertEqual(padpath.to_wsl(board, "SPIKE2-VPX"), "/windows/c/Games/rig-board")

    def test_windows_share_lookup_retries_after_wsl_starts(self):
        share = r"\\wsl.localhost\SPIKE2-VPX\dev\shm"
        with patch.object(padpath, "_wsl", side_effect=[None, share]) as wsl:
            self.assertIsNone(padpath.to_win("/dev/shm", "SPIKE2-VPX"))
            self.assertEqual(padpath.to_win("/dev/shm", "SPIKE2-VPX"), share)
        self.assertEqual(wsl.call_count, 2)

    def test_path_cache_uses_the_distro_from_the_environment(self):
        board = r"C:\Games\rig-board"
        with patch.object(padpath, "_wsl", side_effect=["/mnt/c/Games/rig-board", "/windows/c/Games/rig-board"]):
            with patch.dict(os.environ, {"PAD_WSL_DISTRO": "Ubuntu"}):
                self.assertEqual(padpath.to_wsl(board), "/mnt/c/Games/rig-board")
            with patch.dict(os.environ, {"PAD_WSL_DISTRO": "SPIKE2-VPX"}):
                self.assertEqual(padpath.to_wsl(board), "/windows/c/Games/rig-board")

    def test_distro_uses_registry_before_running_wsl_list(self):
        with patch.dict(os.environ, {}, clear=False), \
                patch.object(padlaunch, "kit_load", return_value={}), \
                patch.object(padlaunch, "registered", return_value=["Ubuntu", "spike2-vpx"]) as reg, \
                patch.object(padlaunch, "distros") as distros:
            os.environ.pop("PAD_WSL_DISTRO", None)
            self.assertEqual(padlaunch.distro(), padlaunch.RUNTIME_DISTRO)
        reg.assert_called_once_with()
        distros.assert_not_called()

    def test_distro_falls_back_to_wsl_list_when_registry_unavailable(self):
        with patch.dict(os.environ, {}, clear=False), \
                patch.object(padlaunch, "kit_load", return_value={}), \
                patch.object(padlaunch, "registered", return_value=None), \
                patch.object(padlaunch, "distros", return_value=[padlaunch.RUNTIME_DISTRO]) as distros:
            os.environ.pop("PAD_WSL_DISTRO", None)
            self.assertEqual(padlaunch.distro(), padlaunch.RUNTIME_DISTRO)
        distros.assert_called_once_with()

    def test_registry_ignores_distros_that_are_still_installing(self):
        records = {"managed": {"DistributionName": "SPIKE2-VPX", "State": 3},
                   "ubuntu": {"DistributionName": "Ubuntu", "State": 1}}
        registry = Mock()
        root, managed, ubuntu = MagicMock(), MagicMock(), MagicMock()
        root.__enter__.return_value = "root"
        managed.__enter__.return_value = "managed"
        ubuntu.__enter__.return_value = "ubuntu"
        registry.OpenKey.side_effect = [root, managed, ubuntu]
        registry.QueryInfoKey.return_value = (2, 0, 0)
        registry.EnumKey.side_effect = list(records)
        registry.QueryValueEx.side_effect = lambda key, value: (records[key][value], None)
        with patch.dict(sys.modules, {"winreg": registry}):
            self.assertEqual(padlaunch.registered(), ["Ubuntu"])

    def test_account_uses_single_wsl_call_and_does_not_cache_empty_failure(self):
        fail = Mock(returncode=1, stdout=b"")
        partial = Mock(returncode=0, stdout=b"pad:x:1000:1000:::/bin/bash\n")
        ok = Mock(returncode=0, stdout=b"pad:x:1000:1000::/home/pad:/bin/bash\n")
        with patch.object(padlaunch, "_run", side_effect=[fail, partial, ok]) as run:
            self.assertEqual(padlaunch.account("SPIKE2-VPX"), ("", ""))
            self.assertEqual(padlaunch.account("SPIKE2-VPX"), ("pad", ""))
            self.assertEqual(padlaunch.account("SPIKE2-VPX"), ("pad", "/home/pad"))
            self.assertEqual(padlaunch.account("SPIKE2-VPX"), ("pad", "/home/pad"))
        self.assertEqual(run.call_count, 3)

    def test_native_lcd_transport_env_forwarded_to_wsl(self):
        with patch.object(padpath, "to_wsl", side_effect=lambda path, _: path), \
                patch.object(padlaunch, "win_python", return_value=None), \
                patch.dict(os.environ, {"PAD_NATIVE_LCD_TRANSPORT": "file"}):
            launch = padlaunch.Launch("godzilla_le", "/cards/godzilla.raw", dist="SPIKE2-VPX")
            launch.slot = 1
            launch.native_lcd = Path("spike2-vpx-lcd-1") / "lcd.rgb"
            launch.board_env = Mock(return_value=[])
            launch.cache_env = Mock(return_value=[])
            env = dict(entry.split("=", 1) for entry in launch.env())
        self.assertEqual(env["PAD_NATIVE_LCD"], "/dev/shm/spike2-vpx-lcd-1/lcd.rgb")
        self.assertEqual(env["PAD_NATIVE_LCD_TRANSPORT"], "file")


def _vpx_sdk():
    if configured := os.environ.get("VPX_PLUGIN_SDK"):
        return Path(configured)
    build_root = ROOT / "installer" / "build"
    if not build_root.is_dir():
        return None
    candidates = sorted(build_root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
    for folder in candidates:
        sdk = folder / "vpx-plugin-sdk"
        if all((sdk / header).is_file() for header in ("ControllerPlugin.h", "LoggingPlugin.h", "MsgPlugin.h")):
            return sdk
    return None


def _pack_frame(sequence, rgb_byte):
    header = struct.pack("<QQ", PADLCD_FRAME_MAGIC, sequence)
    return header + bytes([rgb_byte]) * PADLCD_FRAME_BYTES


class _DisplayFrame(ctypes.Structure):
    _fields_ = [("frameId", ctypes.c_uint), ("frame", ctypes.c_void_p)]


_GET_RENDER_FRAME = ctypes.CFUNCTYPE(_DisplayFrame, ctypes.c_void_p)
_MSG_CALLBACK = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)


class _DisplaySrcId(ctypes.Structure):
    _fields_ = [
        ("id", ctypes.c_uint64),
        ("overrideId", ctypes.c_uint64),
        ("width", ctypes.c_uint),
        ("height", ctypes.c_uint),
        ("hardware", ctypes.c_uint32),
        ("callContext", ctypes.c_void_p),
        ("frameFormat", ctypes.c_uint),
        ("GetRenderFrame", _GET_RENDER_FRAME),
        ("identifyFormat", ctypes.c_uint),
        ("GetIdentifyFrame", _GET_RENDER_FRAME),
    ]


class _GetDisplaySrcMsg(ctypes.Structure):
    _fields_ = [
        ("maxEntryCount", ctypes.c_uint),
        ("count", ctypes.c_uint),
        ("entries", ctypes.POINTER(_DisplaySrcId)),
    ]


_GET_ENDPOINT = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.c_char_p)
_GET_ENDPOINT_INFO = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_void_p)
_GET_MSG_ID = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.c_char_p, ctypes.c_char_p)
_SUBSCRIBE_MSG = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_uint, _MSG_CALLBACK, ctypes.c_void_p)
_UNSUBSCRIBE_MSG = ctypes.CFUNCTYPE(None, ctypes.c_uint, _MSG_CALLBACK, ctypes.c_void_p)
_BROADCAST_MSG = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_uint, ctypes.c_void_p)
_SEND_MSG = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_uint, ctypes.c_uint32, ctypes.c_void_p)
_RELEASE_MSG_ID = ctypes.CFUNCTYPE(None, ctypes.c_uint)
_REG_SETTING = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_void_p)
_RUN_MAIN = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_double, ctypes.c_void_p, ctypes.c_void_p)
_FLUSH_CB = ctypes.CFUNCTYPE(None, ctypes.c_uint32)


class _MsgPluginAPI(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_int),
        ("GetPluginEndpoint", _GET_ENDPOINT),
        ("GetEndpointInfo", _GET_ENDPOINT_INFO),
        ("GetMsgID", _GET_MSG_ID),
        ("SubscribeMsg", _SUBSCRIBE_MSG),
        ("UnsubscribeMsg", _UNSUBSCRIBE_MSG),
        ("BroadcastMsg", _BROADCAST_MSG),
        ("SendMsg", _SEND_MSG),
        ("ReleaseMsgID", _RELEASE_MSG_ID),
        ("RegisterSetting", _REG_SETTING),
        ("SaveSetting", _REG_SETTING),
        ("RunOnMainThread", _RUN_MAIN),
        ("FlushPendingCallbacks", _FLUSH_CB),
    ]


@unittest.skipUnless(sys.platform == "win32" and
                     (os.environ.get("VPX_PLUGIN_SDK") or shutil.which("cmake") and _vpx_sdk()),
                     "Requires Windows CMake toolchain and VPX Plugin SDK headers")
class Spike2LcdPluginTransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = TemporaryDirectory(prefix="spike2lcd-test-")
        cls.addClassCleanup(scratch.cleanup)
        build_dir = Path(scratch.name) / "build"
        sdk = _vpx_sdk()
        subprocess.run(
            ["cmake", "-S", str(ROOT / "plugins" / "spike2lcd"), "-B", str(build_dir),
             "-A", "x64", f"-DVPX_PLUGIN_SDK={sdk}"],
            check=True, timeout=120,
        )
        subprocess.run(
            ["cmake", "--build", str(build_dir), "--config", "Release"],
            check=True, timeout=120,
        )
        cls.dll_path = build_dir / "Release" / "plugin-spike2lcd64.dll"
        cls.dll = ctypes.CDLL(str(cls.dll_path))
        cls.dll.Spike2LCDPluginLoad.argtypes = [ctypes.c_uint32, ctypes.POINTER(_MsgPluginAPI)]
        cls.dll.Spike2LCDPluginLoad.restype = None
        cls.dll.Spike2LCDPluginUnload.argtypes = []
        cls.dll.Spike2LCDPluginUnload.restype = None

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "dll"):
            # Release DLL handle on Windows so the temp directory can be removed cleanly.
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.FreeLibrary.argtypes = [ctypes.c_void_p]
            kernel32.FreeLibrary(ctypes.c_void_p(cls.dll._handle))

    def _run_plugin(self, env_updates, body):
        msg_ids = {}
        subscribers = {}

        def get_msg_id(ns, name):
            key = (ns.decode("ascii"), name.decode("ascii"))
            if key not in msg_ids:
                msg_ids[key] = len(msg_ids) + 1
            return msg_ids[key]

        def subscribe(_ep, mid, cb, ctx):
            subscribers[mid] = (cb, ctx)

        def unsubscribe(mid, _cb, _ctx):
            subscribers.pop(mid, None)

        api = _MsgPluginAPI(
            version=1,
            GetPluginEndpoint=_GET_ENDPOINT(lambda _id: 0),
            GetEndpointInfo=_GET_ENDPOINT_INFO(lambda _ep, _info: None),
            GetMsgID=_GET_MSG_ID(get_msg_id),
            SubscribeMsg=_SUBSCRIBE_MSG(subscribe),
            UnsubscribeMsg=_UNSUBSCRIBE_MSG(unsubscribe),
            BroadcastMsg=_BROADCAST_MSG(lambda _ep, _mid, _data: None),
            SendMsg=_SEND_MSG(lambda _ep, _mid, _target, _data: None),
            ReleaseMsgID=_RELEASE_MSG_ID(lambda _mid: None),
            RegisterSetting=_REG_SETTING(lambda _ep, _def: None),
            SaveSetting=_REG_SETTING(lambda _ep, _def: None),
            RunOnMainThread=_RUN_MAIN(lambda _ep, _d, _cb, _ctx: None),
            FlushPendingCallbacks=_FLUSH_CB(lambda _ep: None),
        )

        def query_render():
            entry = _DisplaySrcId()
            req = _GetDisplaySrcMsg(maxEntryCount=1, count=0, entries=ctypes.pointer(entry))
            cb, ctx = subscribers[msg_ids[("Controller", "GetDisplays:1")]]
            cb(msg_ids[("Controller", "GetDisplays:1")], ctx, ctypes.byref(req))
            self.assertEqual(req.count, 1)
            return entry.GetRenderFrame(entry.callContext)

        with patch.dict(os.environ, env_updates, clear=False):
            self.dll.Spike2LCDPluginLoad(1, ctypes.byref(api))
            try:
                start_cb, start_ctx = subscribers[msg_ids[("VPX", "OnGameStart:1")]]
                stop_cb, stop_ctx = subscribers[msg_ids[("VPX", "OnGameEnd:1")]]
                start_cb(msg_ids[("VPX", "OnGameStart:1")], start_ctx, None)
                try:
                    body(query_render)
                finally:
                    t0 = time.monotonic()
                    stop_cb(msg_ids[("VPX", "OnGameEnd:1")], stop_ctx, None)
                    self.assertLess(time.monotonic() - t0, 1.0)
            finally:
                self.dll.Spike2LCDPluginUnload()

    def _wait_pixel(self, query_render, expected_byte, timeout=2.0):
        deadline = time.monotonic() + timeout
        last_val = None
        while time.monotonic() < deadline:
            frame = query_render()
            if frame.frame:
                first = ctypes.string_at(frame.frame, 1)[0]
                last_val = first
                if first == expected_byte:
                    return frame.frameId
            time.sleep(0.01)
        self.fail(f"Timed out waiting for pixel byte {expected_byte:#x}, last saw {last_val}")

    def test_streams_frames_over_tcp_and_reconnects_on_new_port(self):
        with TemporaryDirectory() as folder:
            lcd_path = Path(folder) / "lcd.rgb"
            port_path = Path(folder) / "lcd.rgb.port"

            def start_server(frames):
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                srv.bind(("127.0.0.1", 0))
                srv.listen(1)
                port = srv.getsockname()[1]

                def serve():
                    srv.settimeout(3.0)
                    try:
                        conn, _ = srv.accept()
                    except OSError:
                        return
                    with conn:
                        for packet in frames:
                            conn.sendall(packet)
                            time.sleep(0.02)
                thread = threading.Thread(target=serve, daemon=True)
                thread.start()
                return srv, port, thread

            srv1, port1, t1 = start_server([_pack_frame(100, 0x33), _pack_frame(200, 0x77)])
            port_path.write_text(f"{port1}\n", encoding="ascii")

            def exercise(query_render):
                try:
                    self._wait_pixel(query_render, 0x77)
                    self.assertFalse(lcd_path.exists())
                    t1.join(timeout=2.0)
                finally:
                    srv1.close()

                # Simulate padglhost restarting on a new loopback port.
                srv2, port2, t2 = start_server([_pack_frame(300, 0xAB)])
                try:
                    port_path.write_text(f"{port2}\n", encoding="ascii")
                    self._wait_pixel(query_render, 0xAB)
                    t2.join(timeout=2.0)
                finally:
                    srv2.close()

            self._run_plugin({"PAD_NATIVE_LCD": str(lcd_path), "PAD_NATIVE_LCD_TRANSPORT": "auto"}, exercise)

    def test_falls_back_to_file_when_tcp_port_refuses_connection(self):
        with TemporaryDirectory() as folder:
            lcd_path = Path(folder) / "lcd.rgb"
            port_path = Path(folder) / "lcd.rgb.port"
            # Pick a closed loopback port.
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind(("127.0.0.1", 0))
                closed_port = probe.getsockname()[1]
            port_path.write_text(f"{closed_port}\n", encoding="ascii")
            lcd_path.write_bytes(_pack_frame(500, 0x5A))

            def exercise(query_render):
                self._wait_pixel(query_render, 0x5A, timeout=3.0)

            self._run_plugin({"PAD_NATIVE_LCD": str(lcd_path), "PAD_NATIVE_LCD_TRANSPORT": "auto"}, exercise)

    def test_late_tcp_preserves_the_render_snapshot_and_drops_stale_frames(self):
        with TemporaryDirectory() as folder, socket.socket() as server:
            lcd_path = Path(folder) / "lcd.rgb"
            lcd_path.write_bytes(_pack_frame(100, 0x11))
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            server.settimeout(2.0)

            def exercise(query_render):
                self._wait_pixel(query_render, 0x11)
                old = query_render()
                lcd_path.with_suffix(".rgb.port").write_text(f"{server.getsockname()[1]}\n", encoding="ascii")
                conn, _ = server.accept()
                with conn:
                    conn.settimeout(2.0)
                    conn.sendall(_pack_frame(90, 0x22))
                    conn.sendall(_pack_frame(200, 0x33))
                    with ThreadPoolExecutor(max_workers=1) as renderer:
                        new_id = renderer.submit(self._wait_pixel, query_render, 0x33).result(timeout=3)
                    # Publishing and rendering on another thread leave this
                    # render thread's previous snapshot untouched.
                    self.assertEqual(ctypes.string_at(old.frame, PADLCD_FRAME_BYTES),
                                     bytes([0x11]) * PADLCD_FRAME_BYTES)
                    self.assertEqual(new_id, old.frameId + 1)
                    new = query_render()
                    self.assertEqual(ctypes.string_at(new.frame, PADLCD_FRAME_BYTES),
                                     bytes([0x33]) * PADLCD_FRAME_BYTES)

            self._run_plugin({"PAD_NATIVE_LCD": str(lcd_path), "PAD_NATIVE_LCD_TRANSPORT": "auto"}, exercise)

    def test_recovers_on_the_same_port_after_forwarding_becomes_available(self):
        with TemporaryDirectory() as folder, socket.socket() as server:
            lcd_path = Path(folder) / "lcd.rgb"
            server.bind(("127.0.0.1", 0))
            server.settimeout(5.0)
            lcd_path.with_suffix(".rgb.port").write_text(f"{server.getsockname()[1]}\n", encoding="ascii")
            lcd_path.write_bytes(_pack_frame(100, 0x12))

            def exercise(query_render):
                self._wait_pixel(query_render, 0x12)
                time.sleep(1.5)  # The port is published before Windows can connect.
                server.listen(1)
                conn, _ = server.accept()
                with conn:
                    conn.settimeout(2.0)
                    conn.sendall(_pack_frame(200, 0x34))
                    self._wait_pixel(query_render, 0x34)

            self._run_plugin({"PAD_NATIVE_LCD": str(lcd_path), "PAD_NATIVE_LCD_TRANSPORT": "auto"}, exercise)

    def test_stalled_tcp_connection_falls_back_to_a_newer_file_frame(self):
        with TemporaryDirectory() as folder, socket.socket() as server:
            lcd_path = Path(folder) / "lcd.rgb"
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            server.settimeout(2.0)
            lcd_path.with_suffix(".rgb.port").write_text(f"{server.getsockname()[1]}\n", encoding="ascii")
            lcd_path.write_bytes(_pack_frame(100, 0x12))

            def exercise(query_render):
                conn, _ = server.accept()
                with conn:
                    conn.settimeout(2.0)
                    conn.sendall(_pack_frame(200, 0x34))
                    frame_id = self._wait_pixel(query_render, 0x34)
                    self.assertEqual(conn.recv(1), b"")  # Reader timed out with no more frames.
                    time.sleep(0.05)  # Give the file poll a chance to see the old frame.
                    self.assertEqual(query_render().frameId, frame_id)
                    lcd_path.write_bytes(_pack_frame(300, 0x56))
                    self._wait_pixel(query_render, 0x56)

            self._run_plugin({"PAD_NATIVE_LCD": str(lcd_path), "PAD_NATIVE_LCD_TRANSPORT": "auto"}, exercise)

    def test_file_frames_keep_up_during_an_incomplete_tcp_frame(self):
        with TemporaryDirectory() as folder, socket.socket() as server:
            lcd_path = Path(folder) / "lcd.rgb"
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            server.settimeout(2.0)
            lcd_path.with_suffix(".rgb.port").write_text(f"{server.getsockname()[1]}\n", encoding="ascii")

            def exercise(query_render):
                conn, _ = server.accept()
                with conn:
                    packet = _pack_frame(300, 0x34)
                    conn.sendall(packet[:128])
                    lcd_path.write_bytes(_pack_frame(100, 0x12))
                    self._wait_pixel(query_render, 0x12, timeout=0.5)
                    lcd_path.write_bytes(_pack_frame(200, 0x56))
                    self._wait_pixel(query_render, 0x56, timeout=0.5)
                    conn.sendall(packet[128:])
                    self._wait_pixel(query_render, 0x34)

            self._run_plugin({"PAD_NATIVE_LCD": str(lcd_path), "PAD_NATIVE_LCD_TRANSPORT": "auto"}, exercise)

    def test_file_transport_override_ignores_live_tcp_port(self):
        with TemporaryDirectory() as folder:
            lcd_path = Path(folder) / "lcd.rgb"
            port_path = Path(folder) / "lcd.rgb.port"
            accepted = threading.Event()
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.bind(("127.0.0.1", 0))
            srv.listen(1)
            port_path.write_text(f"{srv.getsockname()[1]}\n", encoding="ascii")
            lcd_path.write_bytes(_pack_frame(600, 0xC3))

            def watcher():
                srv.settimeout(0.5)
                try:
                    conn, _ = srv.accept()
                    conn.close()
                    accepted.set()
                except OSError:
                    pass

            thread = threading.Thread(target=watcher, daemon=True)
            thread.start()
            try:
                def exercise(query_render):
                    self._wait_pixel(query_render, 0xC3)
                    time.sleep(0.1)
                    self.assertFalse(accepted.is_set())

                self._run_plugin({"PAD_NATIVE_LCD": str(lcd_path), "PAD_NATIVE_LCD_TRANSPORT": "file"}, exercise)
            finally:
                srv.close()
                thread.join(timeout=1.0)
