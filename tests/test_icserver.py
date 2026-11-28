"""Exercise the local Insider Connected API over HTTP."""

from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from uuid import UUID


RIG = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu"
with patch.object(sys, "path", [str(RIG), *sys.path]):
    import icprovision
    import icserver


class InsiderServerTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.state = folder / "state.json"
        self.qr = folder / "padqr"
        self.server = None
        self.addCleanup(self.stop_server)
        self.start_server()

    def start_server(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        self.port = self.server.server_port
        store = icserver.InsiderStore(self.state, f"http://127.0.0.1:{self.port}", self.qr)
        self.server.RequestHandlerClass = icserver.make_handler(store, verbose=False)
        self.worker = threading.Thread(target=self.server.serve_forever)
        self.worker.start()

    def stop_server(self):
        if self.server is not None:
            self.server.shutdown()
            self.worker.join()
            self.server.server_close()
            self.server = None

    def request(self, path, body=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            if body is None:
                conn.request("GET", path)
            else:
                conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, response.headers, json.load(response)
        finally:
            conn.close()

    def test_registration_is_required_and_survives_server_restart(self):
        registration = {
            "serial_number": "SPI-ZIL-555653",
            "machine_configuration_number": "555653-T7-A8A8A8A8A8A8",
            "model_number": "T7",
            "mac_address": "00:11:22:33:44:55",
        }
        auth = "/api/v3/game/game_auth/"
        lost_uuid = "11111111-2222-4333-8444-555555555555"
        rejected = auth + "?machine_uuid=" + lost_uuid
        status, headers, _ = self.request(rejected)
        self.assertEqual((status, headers["App-Status-Code"]), (404, "101"))
        self.assertEqual(self.request(auth, {"machine_uuid": ""})[0], 404)
        self.assertEqual(json.loads(self.state.read_text())["machines"], {})

        register = "/api/v3/game/game_register/"
        status, headers, first = self.request(register, registration)
        self.assertEqual((status, headers["App-Status-Code"]), (200, "100"))
        device_token = headers["Device-Token"]
        uid = first["machine"]["uid"]
        self.assertEqual(self.request(register, registration)[2]["machine_uuid"], uid)
        second = self.request(register, {**registration, "model_number": "U5"})[2]
        self.assertNotEqual(second["machine_uuid"], uid)
        # Even a matching cabinet configuration cannot authenticate a stale UUID.
        self.assertEqual(self.request(rejected + "&machine_configuration_number="
                                      + registration["machine_configuration_number"])[0], 404)

        self.stop_server()
        self.start_server()
        status, headers, authenticated = self.request(auth + "?machine_uuid=" + uid)
        self.assertEqual((status, headers["Device-Token"]), (200, device_token))
        self.assertTrue(authenticated["success"])
        self.assertTrue(authenticated["authorized"])
        self.assertEqual(authenticated["machine"]["uid"], uid)

    def test_provisioning_writes_only_the_board_uuid_and_reuses_it_on_reboot(self):
        folder = self.state.parent
        game = folder / "game"
        game.write_bytes(b"fixture")
        chip = folder / "nvram-godzilla_le.bin"
        original = bytearray(icprovision.EEPROM_SIZE)
        original[0x2000] = 0x42
        chip.write_bytes(original)
        url = f"http://127.0.0.1:{self.port}"

        self.assertFalse(icprovision.provision(game, folder, url, "godzilla_le"))
        self.assertEqual(chip.read_bytes(), original)
        with patch.object(icprovision, "uses_board_uuid", return_value=True):
            self.assertTrue(icprovision.provision(game, folder, url, "godzilla_le"))
            uid, = json.loads(self.state.read_text())["machines"]
            record = UUID(uid).bytes
            original[0x1800:0x1812] = record + icprovision.checksum(record)
            self.assertEqual(chip.read_bytes(), original)
            self.assertTrue(icprovision.provision(game, folder, url, "godzilla_le"))
            self.assertEqual(chip.read_bytes(), original)
            _, _, reply = self.request(
                "/api/v3/game/game_auth/?machine_uuid=" + uid
                + "&machine_configuration_number=555653-T7-A8A8A8A8A8A8&code_version=1.16.0"
            )
            self.assertEqual(reply["machine"]["game_model"]["number"], "T7")
            self.assertEqual(reply["machine"]["game_model"]["version"], "1.16.0")

    def test_qr_login_and_session_endpoints(self):
        uid = icserver.DEFAULT_PLAYER_UUID
        setup_qr = "REG:T:ETH;U:" + uid.replace("-", "") + ";"
        status, _, _ = self.request("/__local/scan_qr", {"qr_text": setup_qr})
        self.assertEqual(status, 200)
        self.assertEqual(self.qr.read_text(), setup_qr + "\n")
        status, _, player = self.request("/api/v3/game/player_auth/", {"user_uuid": uid})
        self.assertEqual(status, 200)
        self.assertTrue(player["success"])
        self.assertTrue(player["authorized"])
        self.assertEqual(player["user"]["user_uuid"], uid)
        self.assertEqual(player["user"]["profile"]["user_uuid"], uid)

        endpoint = "/api/v3/game/session_"
        payload = {"session_uuid": "8a993f1d-a8c8-4332-8db3-2eff95c1eaba"}
        status, _, session = self.request(endpoint + "start/", payload)
        self.assertEqual(status, 200)
        self.assertEqual(session["session_uuid"], payload["session_uuid"])
        self.assertEqual(self.request(endpoint + "start/", payload)[2], session)
        self.assertEqual(self.request(endpoint + "update/", payload)[0], 200)
        self.assertEqual(self.request(endpoint + "end/", payload)[0], 200)
        saved, = json.loads(self.state.read_text())["sessions"]
        self.assertEqual(len(saved["updates"]), 2)
        self.assertIsNotNone(saved["ended_at"])

    def test_local_achievements_use_completed_native_sessions(self):
        uid = icserver.DEFAULT_PLAYER_UUID
        endpoint = "/api/v3/game/session_"
        for index in range(6):
            start = {"game_settings": {"game_title_code": "ZIL"}}
            _, _, session = self.request(endpoint + "start/", start)
            end = {"session_uuid": session["session_uuid"], "final": [
                {"user_uuid": uid, "abort": index == 0, "total_balls_played": 3, "score": index},
            ]}
            self.assertEqual(self.request(endpoint + "end/", end)[0], 200)
            self.assertEqual(self.request(endpoint + "end/", end)[0], 200)

        status, _, response = self.request("/__local/achievements")
        self.assertEqual(status, 200)
        title, = response["titles"]
        self.assertEqual(title["games_completed"], 5)
        self.assertEqual(title["best_score"], 5)
        self.assertTrue(all(item["unlocked_at"] for item in title["achievements"]))
        self.stop_server()
        old_state = json.loads(self.state.read_text())
        old_state.pop("local_progress")
        self.state.write_text(json.dumps(old_state))
        self.start_server()
        self.assertEqual(self.request("/__local/achievements")[2], response)
