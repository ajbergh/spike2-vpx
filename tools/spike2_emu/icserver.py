#!/usr/bin/env python3
"""icserver.py - Local private Stern Insider Connected server for SPIKE 2 VPX.

Serves the Stern Insider Connected REST API locally on loopback (default
127.0.0.1:18443) so Stern's own conagent (with icshim.so preloaded) can bring
any emulated SPIKE 2 title online without contacting Stern's production servers.

Persists registered machines, local Insider player profiles, Home Team roster,
game sessions, player properties, achievements, and high scores in a single
JSON store (default: $PAD_HOME/spike2-vpx-ic/state.json).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import struct
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse
import uuid
import zlib


APP_STATUS_SUCCESS = 100
APP_STATUS_FAILURE = 101

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18443
DEFAULT_PLAYER_UUID = "11111111-1111-4111-8111-111111111111"
LOCAL_MILESTONES = (
    ("first_game", "First Game", "Finish a signed-in game."),
    ("five_games", "Five Games", "Finish five signed-in games on this title."),
    ("beat_your_best", "Beat Your Best", "Beat your previous best score on this title."),
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_avatar_png(rgb_hex: str = "2a6fdb", size: int = 64) -> bytes:
    """Generate a tiny solid-color PNG avatar with zero external dependencies."""
    h = rgb_hex.lstrip("#")
    if len(h) != 6:
        h = "2a6fdb"
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        r, g, b = 42, 111, 219

    raw = bytearray()
    cx = cy = (size - 1) / 2.0
    rad2 = (size * 0.44) ** 2
    for y in range(size):
        raw.append(0)  # filter type 0
        for x in range(size):
            d2 = (x - cx) ** 2 + (y - cy) ** 2
            if d2 <= rad2:
                raw.extend((r, g, b, 255))
            else:
                raw.extend((20, 24, 34, 255))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )


def _default_state() -> dict:
    return {
        "version": 1,
        "config": {
            "location_name": "Home Arcade",
            "motd": "SPIKE 2 VPX Local Insider Connected",
            "home_team_enabled": True,
        },
        "machines": {},
        "players": {
            DEFAULT_PLAYER_UUID: {
                "user_uuid": DEFAULT_PLAYER_UUID,
                "username": "PLAYER1",
                "first_name": "Player 1",
                "initials": "PL1",
                "background_color_rgb": "2a6fdb",
                "groups": ["insider"],
                "home_team": True,
            }
        },
        "achievements": {},
        "local_progress": {},
        "properties": {},
        "data_store": {},
        "sessions": [],
        "high_scores": [],
        "next_session_id": 1,
    }


class InsiderStore:
    """Thread-safe persistent JSON store for the local Insider Connected server."""

    def __init__(self, path: Path, base_url: str, qr_file: Path | None = None):
        self.path = Path(path)
        self.base_url = base_url.rstrip("/")
        self.qr_file = Path(qr_file) if qr_file else None
        self._lock = threading.RLock()
        self._state = _default_state()
        self._avatar_cache: dict[str, tuple[bytes, str]] = {}
        self.load()

    def load(self) -> None:
        with self._lock:
            if self.path.is_file():
                try:
                    loaded = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        base = _default_state()
                        base.update(loaded)
                        self._state = base
                        if "local_progress" not in loaded:
                            for session in self._state["sessions"]:
                                if session.get("ended_at") and session.get("updates"):
                                    self._record_local_progress(
                                        session, session["updates"][-1]["data"], session["ended_at"]
                                    )
                except (OSError, ValueError):
                    pass
            if not self._state.get("players"):
                self._state["players"] = _default_state()["players"]
            self.save()

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self._state, indent=2, sort_keys=True), encoding="utf-8")
            os.replace(tmp, self.path)

    def avatar_for(self, rgb_hex: str) -> tuple[bytes, str]:
        key = (rgb_hex or "2a6fdb").lstrip("#").lower()
        if len(key) != 6:
            key = "2a6fdb"
        if key not in self._avatar_cache:
            png = _make_avatar_png(key)
            self._avatar_cache[key] = (png, hashlib.sha256(png).hexdigest())
        return self._avatar_cache[key]

    def format_user(self, rec: dict) -> dict:
        uid = rec["user_uuid"]
        rgb = (rec.get("background_color_rgb") or "2a6fdb").lstrip("#")
        _, sha = self.avatar_for(rgb)
        acct_hash = hashlib.sha256(uid.encode("utf-8")).hexdigest()[:16]
        acct_num = int(acct_hash[:12], 16)
        return {
            "uuid": uid,
            "user_uuid": uid,
            "username": rec.get("username") or "PLAYER1",
            "first_name": rec.get("first_name") or rec.get("username") or "Player",
            "initials": (rec.get("initials") or "PL1")[:3].upper(),
            "account_hash": acct_hash,
            "account_number_64": str(acct_num),
            "background_color_rgb": rgb,
            "avatar_url": f"{self.base_url}/cdn/avatars/{rgb}.png",
            "avatar_sha256": sha,
            "groups": list(rec.get("groups") or ["insider"]),
            "insider": True,
            "pro_account": False,
            "team_stern": False,
        }

    def get_or_create_player(self, user_uuid: str) -> dict:
        with self._lock:
            uid = (user_uuid or "").strip()
            if not uid:
                uid = DEFAULT_PLAYER_UUID
            players = self._state["players"]
            if uid not in players:
                idx = len(players) + 1
                players[uid] = {
                    "user_uuid": uid,
                    "username": f"PLAYER{idx}",
                    "first_name": f"Player {idx}",
                    "initials": f"P{idx:02d}"[:3],
                    "background_color_rgb": "2a6fdb",
                    "groups": ["insider"],
                    "home_team": True,
                }
                self.save()
            return self.format_user(players[uid])

    def upsert_player(self, payload: dict) -> dict:
        with self._lock:
            uid = (payload.get("user_uuid") or payload.get("uuid") or "").strip()
            if not uid:
                uid = str(uuid.uuid4())
            existing = self._state["players"].get(uid, {})
            username = (payload.get("username") or existing.get("username") or "PLAYER1").strip()[:20]
            first_name = (payload.get("first_name") or existing.get("first_name") or username).strip()[:32]
            initials = (payload.get("initials") or existing.get("initials") or username[:3]).strip()[:3].upper()
            rgb = (payload.get("background_color_rgb") or existing.get("background_color_rgb") or "2a6fdb").lstrip("#")
            home_team = bool(payload.get("home_team", existing.get("home_team", True)))
            rec = {
                "user_uuid": uid,
                "username": username,
                "first_name": first_name,
                "initials": initials,
                "background_color_rgb": rgb,
                "groups": list(payload.get("groups") or existing.get("groups") or ["insider"]),
                "home_team": home_team,
            }
            self._state["players"][uid] = rec
            self.save()
            return self.format_user(rec)

    def list_players(self) -> list[dict]:
        with self._lock:
            return [
                {**self.format_user(rec), "home_team": bool(rec.get("home_team", True))}
                for rec in self._state["players"].values()
            ]

    def home_team_users(self, machine: dict | None = None) -> list[dict]:
        with self._lock:
            if machine and machine.get("home_team_uuids"):
                return [self.get_or_create_player(u) for u in machine["home_team_uuids"]]
            return [
                self.format_user(rec)
                for rec in self._state["players"].values()
                if rec.get("home_team", True)
            ]

    def home_team_uuids(self, machine: dict | None = None) -> list[str]:
        return [u["user_uuid"] for u in self.home_team_users(machine)]

    def register_machine(self, payload: dict) -> dict:
        with self._lock:
            serial = str(payload.get("serial_number") or "SPI-VPX-00000001")
            cabinet_title = str(payload.get("cabinet_title") or "")
            mac = str(payload.get("mac_address") or "00:11:22:33:44:55")
            cfg_num = str(payload.get("machine_configuration_number") or "")
            model_num = str(payload.get("model_number") or "999")
            model_ver = str(payload.get("model_version") or "1.0.0")
            user_uuid = str(payload.get("user_uuid") or DEFAULT_PLAYER_UUID)
            internal_ip = str(payload.get("internal_ip_address") or "127.0.0.1")

            # Multiple emulated titles share the host's MAC address.
            identity = f"spike2-vpx:{serial}:{cabinet_title or model_num}"
            m_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, identity))
            existing = self._state["machines"].get(m_uuid)
            if existing is None:
                tok = hashlib.sha256(f"tok:{m_uuid}".encode()).hexdigest()
                ref = hashlib.sha256(f"ref:{m_uuid}".encode()).hexdigest()
                existing = {
                    "machine_uuid": m_uuid,
                    "cabinet_title": cabinet_title,
                    "serial_number": serial,
                    "mac_address": mac,
                    "machine_configuration_number": cfg_num,
                    "model_number": model_num,
                    "model_version": model_ver,
                    "code_version": model_ver,
                    "internal_ip_address": internal_ip,
                    "registered_to_uuid": user_uuid,
                    "device_token": tok,
                    "device_refresh": ref,
                    "message_number": 1,
                    "home_team_uuids": [],
                    "created_at": _utc_now_iso(),
                }
                self._state["machines"][m_uuid] = existing
            else:
                existing["mac_address"] = mac
                existing["machine_configuration_number"] = cfg_num or existing.get("machine_configuration_number", "")
                existing["model_number"] = model_num or existing.get("model_number", "999")
                existing["model_version"] = model_ver or existing.get("model_version", "1.0.0")
                existing["internal_ip_address"] = internal_ip
                if user_uuid:
                    existing["registered_to_uuid"] = user_uuid
            existing["last_seen"] = _utc_now_iso()
            self.save()
            return existing

    def auth_machine(self, payload: dict) -> dict | None:
        with self._lock:
            m_uuid = str(payload.get("machine_uuid") or "").strip()
            cfg_num = str(payload.get("machine_configuration_number") or "").strip()
            code_ver = str(payload.get("code_version") or "").strip()
            m = self._state["machines"].get(m_uuid)
            if m is None:
                return None
            if cfg_num:
                m["machine_configuration_number"] = cfg_num
                if m.get("cabinet_title"):
                    serial, separator, remainder = cfg_num.partition("-")
                    model = remainder.partition("-")[0]
                    if separator and serial.isascii() and serial.isdecimal() and model.isascii() and model.isalnum():
                        m["model_number"] = model
            if code_ver:
                m["code_version"] = code_ver
                if m.get("cabinet_title"):
                    m["model_version"] = code_ver
            m["last_seen"] = _utc_now_iso()
            self.save()
            return m

    def unregister_machine(self, machine_uuid: str) -> None:
        with self._lock:
            if machine_uuid in self._state["machines"]:
                del self._state["machines"][machine_uuid]
                self.save()

    def format_machine(self, m: dict) -> dict:
        cfg = self._state.get("config", {})
        owner = self.get_or_create_player(m.get("registered_to_uuid") or DEFAULT_PLAYER_UUID)
        ht = self.home_team_users(m)
        now = datetime.now().astimezone()
        tz_off = int(now.utcoffset().total_seconds()) if now.utcoffset() else 0
        tz_abbr = now.tzname() or "UTC"
        return {
            "uid": m["machine_uuid"],
            "uuid": m["machine_uuid"],
            "machine_uuid": m["machine_uuid"],
            "serial_number": m.get("serial_number", ""),
            "machine_configuration_number": m.get("machine_configuration_number", ""),
            "claimed": True,
            "enabled": True,
            "online": True,
            "archived": False,
            "is_at_verified_location": True,
            "enable_cloudwatch_logging": False,
            "registered_to": owner["username"],
            "location": {
                "uid": "local-home-arcade",
                "group": {"uid": "local-home-team"},
                "group.uid": "local-home-team",
                "name": cfg.get("location_name", "Home Arcade"),
                "tz_raw_offset": tz_off,
                "tz_offset": tz_off,
                "next_dst_change": 0,
                "time_zone": "UTC",
                "time_zone_abbr": tz_abbr,
                "is_verified": True,
            },
            "game_model": {
                "number": m.get("model_number", "999"),
                "version": m.get("model_version", "1.0.0"),
                "descriptor_version": 1,
                "title": {
                    "name": "SPIKE 2",
                    "expected_minimum_software_version_change_message": "",
                    "failed_minimum_software_version_change_message": "",
                },
            },
            "group": {
                "uid": "local-home-team",
                "users": ht,
            },
            "home_team": ht,
            "feature_settings": {
                "display_all_access": False,
                "display_message_of_the_day": True,
                "report_player_stats": True,
            },
            "message_of_the_day": cfg.get("motd", "SPIKE 2 VPX Local Insider Connected"),
        }

    def update_home_team(self, machine_uuid: str, user_uuids: list[str]) -> dict | None:
        with self._lock:
            m = self._state["machines"].get(machine_uuid)
            if m is None:
                return None
            m["home_team_uuids"] = [str(u) for u in user_uuids if u]
            self.save()
            return m

    def start_session(self, payload: dict) -> dict:
        with self._lock:
            suuid = str(payload.get("session_uuid") or uuid.uuid4())
            for session in reversed(self._state["sessions"]):
                if session["session_uuid"] == suuid:
                    return session
            sid = int(self._state.get("next_session_id", 1))
            self._state["next_session_id"] = sid + 1
            rec = {
                "session_id": sid,
                "session_uuid": suuid,
                "machine_uuid": payload.get("machine_uuid", ""),
                "started_at": _utc_now_iso(),
                "ended_at": None,
                "payload": payload,
                "updates": [],
            }
            self._state["sessions"].append(rec)
            self._state["sessions"] = self._state["sessions"][-100:]
            self.save()
            return rec

    def update_session(self, payload: dict, ended: bool = False) -> dict:
        with self._lock:
            suuid = str(payload.get("session_uuid") or "")
            target = None
            for rec in reversed(self._state["sessions"]):
                if suuid and rec.get("session_uuid") == suuid:
                    target = rec
                    break
            if target is not None:
                if target.get("ended_at"):
                    return target
                target["updates"].append({"at": _utc_now_iso(), "data": payload})
                if ended:
                    target["ended_at"] = _utc_now_iso()
                    self._record_local_progress(target, payload, target["ended_at"])
                self.save()
            return target or {"session_uuid": suuid}

    def _record_local_progress(self, session: dict, payload: dict, at: str) -> None:
        settings = session["payload"].get("game_settings")
        final = payload.get("final")
        if not isinstance(settings, dict) or not isinstance(final, list):
            return
        game = settings.get("game_title_code")
        if not isinstance(game, str) or not game:
            return
        progress = self._state["local_progress"]
        scores = {}
        for player in final:
            if not isinstance(player, dict) or player.get("abort"):
                continue
            uid = player.get("user_uuid")
            score = player.get("score")
            balls = player.get("total_balls_played")
            if (not isinstance(uid, str) or uid not in self._state["players"]
                    or type(score) is not int or score < 0 or type(balls) is not int or balls <= 0):
                continue
            scores[uid] = max(score, scores.get(uid, 0))
        for uid, score in scores.items():
            record = progress.setdefault(uid, {}).setdefault(
                game, {"games_completed": 0, "best_score": 0, "unlocked": {}}
            )
            if record["games_completed"] and score > record["best_score"]:
                record["unlocked"].setdefault("beat_your_best", at)
            record["games_completed"] += 1
            record["best_score"] = max(score, record["best_score"])
            record["unlocked"].setdefault("first_game", at)
            if record["games_completed"] >= 5:
                record["unlocked"].setdefault("five_games", at)

    def local_achievements(self, user_uuid: str) -> list[dict]:
        with self._lock:
            return [
                {
                    "game_title": game,
                    "games_completed": progress["games_completed"],
                    "best_score": progress["best_score"],
                    "achievements": [
                        {"id": key, "name": name, "description": description,
                         "unlocked_at": progress["unlocked"].get(key)}
                        for key, name, description in LOCAL_MILESTONES
                    ],
                }
                for game, progress in sorted(self._state["local_progress"].get(user_uuid, {}).items())
            ]

    def record_high_score(self, payload: dict) -> None:
        with self._lock:
            self._state["high_scores"].append({"at": _utc_now_iso(), "data": payload})
            self._state["high_scores"] = self._state["high_scores"][-200:]
            self.save()

    def get_player_properties(self, user_uuid: str, game_title: str) -> tuple[dict, str]:
        with self._lock:
            key = f"{user_uuid}:{game_title or 'default'}"
            props = self._state["properties"].get(key, {})
            raw = json.dumps(props, sort_keys=True).encode("utf-8")
            ck = hashlib.sha256(raw).hexdigest()[:16]
            return props, ck

    def set_player_properties(self, user_uuid: str, game_title: str, props: dict) -> str:
        with self._lock:
            key = f"{user_uuid}:{game_title or 'default'}"
            self._state["properties"][key] = props
            self.save()
            raw = json.dumps(props, sort_keys=True).encode("utf-8")
            return hashlib.sha256(raw).hexdigest()[:16]

    def get_player_achievements(self, user_uuid: str, game_title: str) -> list:
        with self._lock:
            key = f"{user_uuid}:{game_title or 'default'}"
            return list(self._state["achievements"].get(key, []))

    def data_store_set(self, key: str, payload: dict) -> str:
        with self._lock:
            self._state["data_store"][key] = payload
            self.save()
            return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]

    def data_store_get(self, key: str) -> tuple[dict, str]:
        with self._lock:
            val = self._state["data_store"].get(key, {})
            ck = hashlib.sha256(json.dumps(val, sort_keys=True).encode()).hexdigest()[:16]
            return val, ck

    def queue_qr_scan(self, qr_text: str) -> bool:
        if not self.qr_file:
            return False
        text = (qr_text or "").strip()
        if not text:
            return False
        self.qr_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.qr_file.with_suffix(".tmp")
        tmp.write_text(text + "\n", encoding="utf-8")
        os.replace(tmp, self.qr_file)
        return True

    def status_summary(self) -> dict:
        with self._lock:
            return {
                "status": "online",
                "base_url": self.base_url,
                "state_file": str(self.path),
                "qr_file": str(self.qr_file) if self.qr_file else "",
                "config": dict(self._state.get("config", {})),
                "machines": list(self._state["machines"].values()),
                "players": self.list_players(),
                "recent_sessions": len(self._state["sessions"]),
                "high_scores": len(self._state["high_scores"]),
            }


def make_handler(store: InsiderStore, verbose: bool = True):
    class ICHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args) -> None:
            if verbose:
                sys.stderr.write(f"[icserver] {self.address_string()} {fmt % args}\n")
                sys.stderr.flush()

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            body = self.rfile.read(length)
            try:
                val = json.loads(body.decode("utf-8"))
                return val if isinstance(val, dict) else {"value": val}
            except ValueError:
                return {"raw": body.decode("utf-8", "replace")}

        def _send_json(self, obj: dict, status: int = 200, *,
                       app_status: int | None = APP_STATUS_SUCCESS,
                       machine: dict | None = None,
                       extra_headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            if app_status is not None:
                self.send_header("App-Status-Code", str(app_status))
            if machine is not None:
                if machine.get("device_token"):
                    self.send_header("Device-Token", machine["device_token"])
                if machine.get("device_refresh"):
                    self.send_header("Device-Refresh", machine["device_refresh"])
                self.send_header("Message-Number", str(machine.get("message_number", 1)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _machine_not_registered(self) -> None:
            self._send_json(
                {"detail": "Machine not registered"},
                status=404,
                app_status=APP_STATUS_FAILURE,
            )

        def _game_auth(self, payload: dict) -> None:
            machine = store.auth_machine(payload)
            if machine is None:
                self._machine_not_registered()
                return
            config = store._state.get("config", {})
            self._send_json(
                {
                    "success": True,
                    "authorized": True,
                    "uid": machine["machine_uuid"],
                    "machine_uuid": machine["machine_uuid"],
                    "machine": store.format_machine(machine),
                    "team": store.home_team_uuids(machine),
                    "message": config.get("motd", "SPIKE 2 VPX Local Insider Connected"),
                    "stern_cdn_url": f"{store.base_url}/cdn",
                    "stern_cdn_auth_key": "local",
                    "stern_speed_test_url": f"{store.base_url}/speedtest",
                    "stern_media_url": f"{store.base_url}/media",
                    "stern_media_auth_key": "local",
                    "feature_settings": {
                        "display_all_access": False,
                        "display_message_of_the_day": True,
                        "report_player_stats": True,
                    },
                },
                machine=machine,
            )

        def _player_auth(self, payload: dict) -> None:
            uid = str(payload.get("user_uuid") or DEFAULT_PLAYER_UUID)
            user = store.get_or_create_player(uid)
            # The game checks both result flags and matches user.profile.user_uuid
            # to the pending scan.
            self._send_json({
                "success": True,
                "authorized": True,
                "user": {**user, "profile": user},
                "profile": user,
            })

        def _send_bytes(self, data: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _query_dict(self) -> dict[str, str]:
            qs = parse_qs(urlparse(self.path).query, keep_blank_values=True)
            return {k: v[0] if v else "" for k, v in qs.items()}

        def _norm_path(self) -> str:
            p = urlparse(self.path).path
            return p.rstrip("/") or "/"

        def do_GET(self) -> None:
            path = self._norm_path()
            q = self._query_dict()

            if path == "/b8Ag3XU6TH/wibbly_wobbly_timey_wimey":
                self._send_json(
                    {"datetime": _utc_now_iso(), "server_timezone": "UTC"},
                    app_status=None,
                )
                return

            if path == "/api/v1/ping":
                self._send_json({"status": "ok", "timestamp": _utc_now_iso()})
                return

            if path == "/api/v3/game/game_auth":
                self._game_auth(q)
                return

            if path == "/api/v3/game/player_auth":
                self._player_auth(q)
                return

            if path == "/api/v2/game/heartbeat":
                m_uuid = str(q.get("machine_uuid") or "")
                m = store.auth_machine({"machine_uuid": m_uuid}) if m_uuid else None
                self._send_json({"status": "ok"}, machine=m)
                return

            if path == "/api/v3/game/game_achievement_descriptors":
                self._send_json({"achievement_descriptors": [], "descriptor_version": 1})
                return

            if path == "/api/v1/game/version_upgrades_available":
                self._send_json({
                    "packages": [],
                    "upgrades": [],
                    "next_software_version_matches": True,
                    "minimum_software_version_matches": True,
                })
                return

            if path == "/api/v1/game/game_configuration":
                cfg = store._state.get("config", {})
                self._send_json({
                    "message_of_the_day": cfg.get("motd", "SPIKE 2 VPX Local Insider Connected"),
                    "feature_settings": {
                        "display_all_access": False,
                        "display_message_of_the_day": True,
                        "report_player_stats": True,
                    },
                    "home_team": store.home_team_users(),
                })
                return

            if path == "/api/v2/game/game_property_descriptors":
                self._send_json({"property_descriptors": [], "descriptor_version": 1})
                return

            if path == "/api/v3/game/game_audit_descriptors":
                self._send_json({"audit_descriptors": [], "descriptor_version": 1})
                return

            if path == "/api/v2/game/player_achievements":
                uid = q.get("user_uuid", DEFAULT_PLAYER_UUID)
                title = q.get("game_title", "")
                self._send_json({
                    "user_uuid": uid,
                    "achievements": store.get_player_achievements(uid, title),
                })
                return

            if path == "/api/v2/game/player_properties":
                uid = q.get("user_uuid", DEFAULT_PLAYER_UUID)
                title = q.get("game_title", "")
                props, ck = store.get_player_properties(uid, title)
                self._send_json({
                    "user_uuid": uid,
                    "player_properties": props,
                    "property_checksum": ck,
                })
                return

            if path == "/api/v1/game/data_retrieve":
                key = q.get("key") or q.get("machine_uuid") or "default"
                payload, ck = store.data_store_get(key)
                self._send_json({"payload": payload, "checksum": ck})
                return

            if path.startswith("/cdn/avatars/") and path.endswith(".png"):
                rgb = path.rsplit("/", 1)[-1][:-4]
                png, _ = store.avatar_for(rgb)
                self._send_bytes(png, "image/png")
                return

            if path == "/speedtest":
                self._send_bytes(b"\x00" * 65536, "application/octet-stream")
                return

            if path == "/__local/status":
                self._send_json(store.status_summary(), app_status=None)
                return

            if path == "/__local/players":
                self._send_json({"players": store.list_players()}, app_status=None)
                return

            if path == "/__local/achievements":
                uid = q.get("user_uuid", DEFAULT_PLAYER_UUID)
                self._send_json({"user_uuid": uid, "titles": store.local_achievements(uid)}, app_status=None)
                return

            # Catch-all for any additional GET endpoints so the game stays online.
            if verbose:
                sys.stderr.write(f"[icserver] unhandled GET {self.path}\n")
                sys.stderr.flush()
            self._send_json({"status": "ok"})

        def do_POST(self) -> None:
            path = self._norm_path()
            body = self._read_json()

            if path == "/api-token-auth":
                self._send_json({"token": "local-spike2-vpx-api-token"}, app_status=None)
                return

            if path == "/__cloudwatch":
                self._send_json({}, app_status=None)
                return

            if path == "/api/v3/game/game_register":
                m = store.register_machine(body)
                cfg = store._state.get("config", {})
                self._send_json(
                    {
                        "success": True,
                        "authorized": True,
                        "uid": m["machine_uuid"],
                        "machine_uuid": m["machine_uuid"],
                        "machine": store.format_machine(m),
                        "team": store.home_team_uuids(m),
                        "message": cfg.get("motd", "SPIKE 2 VPX Local Insider Connected"),
                        "stern_cdn_url": f"{store.base_url}/cdn",
                        "stern_cdn_auth_key": "local",
                        "stern_speed_test_url": f"{store.base_url}/speedtest",
                        "stern_media_url": f"{store.base_url}/media",
                        "stern_media_auth_key": "local",
                    },
                    machine=m,
                )
                return

            if path == "/api/v3/game/game_auth":
                self._game_auth(body)
                return

            if path == "/api/v3/game/player_auth":
                self._player_auth(body)
                return

            if path == "/api/v2/game/heartbeat":
                m_uuid = str(body.get("machine_uuid") or "")
                m = store.auth_machine({"machine_uuid": m_uuid}) if m_uuid else None
                self._send_json({"status": "ok"}, machine=m)
                return

            if path in ("/v1/game/sync_message_number", "/api/v1/game/sync_message_number"):
                m_uuid = str(body.get("machine_uuid") or "")
                msg_no = int(body.get("message_number") or 1)
                m = store.auth_machine({"machine_uuid": m_uuid}) if m_uuid else None
                if m is not None:
                    m["message_number"] = msg_no
                    store.save()
                self._send_json({"message_number": msg_no}, machine=m)
                return

            if path == "/api/v3/game/game_achievement_descriptors":
                self._send_json({"achievement_descriptors": [], "descriptor_version": 1})
                return

            if path == "/api/v3/game/session_start":
                rec = store.start_session(body)
                self._send_json({
                    "session_uuid": rec["session_uuid"],
                    "session_id": rec["session_id"],
                })
                return

            if path == "/api/v3/game/session_update":
                rec = store.update_session(body, ended=False)
                self._send_json({"session_uuid": rec.get("session_uuid", ""), "status": "ok"})
                return

            if path == "/api/v3/game/session_end":
                rec = store.update_session(body, ended=True)
                self._send_json({"session_uuid": rec.get("session_uuid", ""), "status": "ok"})
                return

            if path == "/api/v1/game/change_home_team_group":
                m_uuid = str(body.get("machine_uuid") or "")
                uuids = body.get("user_uuids") or []
                m = store.update_home_team(m_uuid, uuids)
                if m is None:
                    self._machine_not_registered()
                    return
                self._send_json({"machine": store.format_machine(m)}, machine=m)
                return

            if path == "/api/v1/game/high_score_events":
                store.record_high_score(body)
                self._send_json({"status": "ok"})
                return

            if path == "/api/v2/game/player_properties":
                uid = str(body.get("user_uuid") or DEFAULT_PLAYER_UUID)
                title = str(body.get("game_title") or "")
                props = body.get("player_properties") or {}
                ck = store.set_player_properties(uid, title, props if isinstance(props, dict) else {})
                self._send_json({"user_uuid": uid, "property_checksum": ck, "status": "ok"})
                return

            if path == "/api/v1/game/data_store":
                key = str(body.get("key") or body.get("machine_uuid") or "default")
                payload = body.get("payload") if isinstance(body.get("payload"), dict) else body
                ck = store.data_store_set(key, payload)
                self._send_json({"checksum": ck, "status": "ok"})
                return

            if path == "/api/v2/game/game_machine_registration_removed":
                store.unregister_machine(str(body.get("machine_uuid") or ""))
                self._send_json({"status": "ok"})
                return

            if path == "/__local/players":
                user = store.upsert_player(body)
                self._send_json({"player": user}, app_status=None)
                return

            if path == "/__local/scan_qr":
                qr_text = str(body.get("qr_text") or "").strip()
                if not qr_text:
                    uid = str(body.get("user_uuid") or DEFAULT_PLAYER_UUID).strip()
                    store.get_or_create_player(uid)
                    qr_text = f"UUID:{uid}"
                ok = store.queue_qr_scan(qr_text)
                self._send_json({"queued": ok, "qr_text": qr_text}, status=200 if ok else 400, app_status=None)
                return

            if verbose:
                sys.stderr.write(f"[icserver] unhandled POST {self.path}\n")
                sys.stderr.flush()
            self._send_json({"status": "ok"})

        def do_PUT(self) -> None:
            self.do_POST()

        def do_DELETE(self) -> None:
            self.do_POST()

    return ICHandler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local private Stern Insider Connected server.")
    parser.add_argument("--host", default=os.environ.get("PAD_IC_HOST", DEFAULT_HOST))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PAD_IC_PORT", str(DEFAULT_PORT))))
    parser.add_argument(
        "--state",
        default=os.environ.get(
            "PAD_IC_STATE",
            os.path.join(os.environ.get("PAD_HOME") or os.path.expanduser("~"), "spike2-vpx-ic", "state.json"),
        ),
    )
    parser.add_argument("--qr-file", default=os.environ.get("PAD_QR_FILE", ""))
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    base_url = f"http://{args.host}:{args.port}"
    store = InsiderStore(Path(args.state), base_url, Path(args.qr_file) if args.qr_file else None)
    handler = make_handler(store, verbose=not args.quiet)

    class ReusableServer(ThreadingHTTPServer):
        allow_reuse_address = True

    server = ReusableServer((args.host, args.port), handler)
    sys.stderr.write(
        f"[icserver] listening on {base_url} (state: {args.state}"
        f"{', qr: ' + args.qr_file if args.qr_file else ''})\n"
    )
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
