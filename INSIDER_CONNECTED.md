# Stern Insider Connected — Local Private Server & Hardware Emulation Notes

This document summarizes what we reverse-engineered and verified about Stern SPIKE 2's **Insider Connected** stack, what has been implemented and tested live in `spike2-vpx`, and the remaining steps to finish the local private server implementation.

---

## 1. How Stern Insider Connected Works on SPIKE 2

On a real SPIKE 2 cabinet, Insider Connected is a five-part pipeline rather than `game` opening raw internet sockets on its own:

1. **OS Network Layer (`eth0` / `wlan0` + DNS)**
   - `game` enumerates `/sys/class/net/` (`eth0`, `wlan0`) and reads `address`, `operstate`, `carrier`, `ifindex`, `flags`, `type`, `mtu`, `duplex`, and `speed`.
   - DNS uses `/etc/resolv.conf`, which in the SPIKE 2 rootfs is a symlink to `/var/run/resolv.conf` (`/run/resolv.conf`).
   - Both `game` and `conagent` invoke `ifup -i /tmp/network_interface.<iface> <iface>` and `ifdown -i ...` via `system()`.
   - During Guided Setup, `game` runs an internet reachability probe via `/bin/ping -c 1` against `8.8.8.8`, `8.8.4.4`, `1.1.1.1`, `1.0.0.1` and looks for `"1 packets received"` in `/tmp/xs`.

2. **Connectivity MicroSD Card (`/dev/mmcblk2p1` → `/connectivity`)**
   - On real hardware, the Insider Connected kit includes a dedicated MicroSD card mounted at `/connectivity` (`/etc/fstab`: `/dev/mmcblk2p1 /connectivity ext4`).
   - At boot, `game` checks:
     1. `/sbin/hdparm -g /dev/mmcblk2 > /tmp/xs` — parses `sectors = ...` to verify card presence and size (GB).
     2. `/bin/mount > /tmp/xs` — verifies `/dev/mmcblk2p1` is mounted on `/connectivity`.
     3. `/connectivity/EULA` — if missing, `game` treats the card as unformatted and attempts `umount /connectivity`, `fdisk /dev/mmcblk2`, `mkfs.ext3 -m0 /dev/mmcblk2p1`, and `mount /dev/mmcblk2p1 /connectivity`.
   - Subdirectories used by `game`: `/connectivity/cache/`, `/connectivity/files/`, `/connectivity/media_overlay/`, `/connectivity/qr_code_storage/`, `/connectivity/update/`.

3. **Connectivity Agent (`conagent`)**
   - Every Insider Connected title ships its own ARM binary `/games/<title>/conagent` (e.g., `1.0.16`, ~249 KB, dynamically linked against `libcurl.so.4` 7.40.0 and `libssl.so.1.0.0`).
   - On real hardware, `/etc/init.d/game` starts `/etc/init.d/conagent_monitor /games/conagent &` 2 seconds before `./game`.
   - `game` listens as the IPC server (TCP `127.0.0.1:15379` / `/usr/local/spike/agent.uds`) and `conagent` connects as the client.
   - `conagent` performs **all** HTTP/HTTPS traffic on behalf of `game`:
     - Time sync: `GET http://api.sternpinball.io:8345/b8Ag3XU6TH/wibbly_wobbly_timey_wimey/` → expects JSON `{"datetime": "YYYY-MM-DDTHH:MM:SSZ", "server_timezone": "UTC"}`.
     - API token auth: `POST https://api.sternpinball.io/api-token-auth/` with `{"username":"device-stern","password":"device-stern1234"}` → expects `{"token": "..."}`.
     - Machine auth: `GET https://api.sternpinball.io/api/v3/game/game_auth/?machine_uuid=...&machine_configuration_number=...&code_version=...`
     - Machine registration: `POST https://api.sternpinball.io/api/v3/game/game_register/` (body: `serial_number`, `machine_configuration_number`, `model_number`, `model_version`, `user_uuid`, `mac_address`, `internal_ip_address`).
     - Player auth: `/api/v3/game/player_auth/`
     - Achievements, config, Home Team, sessions, audits, heartbeat:
       - `/api/v1/ping/`
       - `/api/v2/game/heartbeat/`
       - `/api/v3/game/game_achievement_descriptors/`
       - `/api/v1/game/game_configuration/`
       - `/api/v1/game/change_home_team_group/`
       - `/api/v2/game/player_achievements/`
       - `/api/v2/game/player_properties/`
       - `/api/v2/game/game_property_descriptors/`
       - `/api/v3/game/game_audit_descriptors/`
       - `/api/v3/game/session_start/`, `session_update/`, `session_end/`
       - `/api/v1/game/high_score_events/`, `alert_events/`, `payment_events/`, `data_store/`, `data_retrieve/`
       - `/api/v1/game/version_upgrades_available/`
       - `/v1/game/sync_message_number/`
       - `/api/v2/game/game_machine_registration_removed/`
   - **Key HTTP Headers & Status Codes verified from `conagent` binary:**
     - `App-Status-Code: 100` = `SUCCESS`, `101` = `FAILURE`.
     - `Device-Token` and `Device-Refresh` headers carry machine tokens.
     - `Authorization: Token <token>` carries the API token.
     - HTTP `404` on `game_auth` tells `conagent` that the server is online (`status |= 0x20`) but the machine is **not registered**.
     - HTTP `200` on `game_auth` requires `stern_cdn_url` and `stern_speed_test_url` in the JSON body; `conagent` sets `status |= 0x2f` (`COMMS_ENABLED | AUTHENTICATED | REGISTERED | ONLINE`).
   - **Key JSON fields verified from `game` (`godzilla_le 1.16.0`) disassembly:**
     - `machine` object uses `"uid"` (not `"uuid"`), `"game_model"` (including `"number"` matching the build's model code, e.g. `"T7"` extracted from `machine_configuration_number` `555653-T7-A8A8A8A8A8A8`, `"title"`, `"descriptor_version"`), `"location"` (`"uid"`, `"group.uid"`, `"name"`, `"tz_raw_offset"`, `"tz_offset"`, `"next_dst_change"`, `"time_zone"`, `"time_zone_abbr"`), `"registered_to"` (string), `"claimed"`, `"enabled"`, `"online"`, `"archived"`, `"is_at_verified_location"`, `"enable_cloudwatch_logging"`.
     - Top-level `"team"` is a JSON array of **user UUID strings** (`["11111111-..."]`) for Home Team pre-authentication.
     - Top-level `"feature_settings"` (`display_all_access`, `display_message_of_the_day`, `report_player_stats`) and `"message"` (MOTD).
     - `user` object fields: `first_name`, `username`, `initials`, `account_hash`, `account_number_64`, `background_color_rgb`, `avatar_url`, `avatar_sha256`, `groups` (`insider`, `pro_account`, `team_stern`).
     - **Important NVRAM registration detail (`0x3c9f4c`):** `parse_machine()` only persists `machine["uid"]` to NVRAM when called with `r2 = 1` (during `game_register`), **not** during `game_auth` (`r2 = 0`). In addition, a machine with Factory Config `serial == 0` (`SPI-ZIL-000000`) is rejected by registration; a non-zero serial is required in the I2C EEPROM cabinet identity record.

4. **Node 4 QR Scanner (`node4-LPC1124_303`, part `520-5790-XX`)**
   - Lives on RS-485 Node Bus address `4`.
   - Switch scan (`0x11`) status bits on Node 4:
     - Bit 0 (`0x01`): `QR Scanner Status Ready`
     - Bit 1 (`0x02`): `QR Scanner Status String` (signals a scanned payload is waiting)
     - Bit 15 (`0x80` in byte 1): `QR Scanner Status No Reader` (must be `0` when present)
   - Node 4 `0xf2` subcommands verified from `game` disassembly (`0x5b2580..0x5b2828`):
     - `0xf2 0x00` (10-byte reply): Reader info — 8-byte ASCII model name (e.g. `"VPX-QR  "`) + `uint16 LE` version (`100` → `1.00`). Displayed in Service Menu as `QR Scanner: 1.42.0 - VPX-QR - 1.00`.
     - `0xf2 0x05` (3-byte reply): Pending QR payload header — `[len_lo, len_hi, type]`.
     - `0xf2 0x06 <off_lo> <off_hi> <chunk_len>` (up to 16 bytes/call): Chunked payload readout from offset.
     - `0xf2 0x03` / `0xf2 0x04` (0-byte ack): Clears the pending QR payload after `game` reads it.
   - **Payload `type` byte (`reply[2]` of `0xf2 0x05`) verified from `game` event `149` handlers:**
     - `type = 0`: **Raw 16-byte binary RFC 4122 UUIDv4** (`uuid_copy()`), used for **Player Login** (`0x2ca674`) and **Register Machine** QR scans (`0x232530`). On real hardware, the Node 4 MCU decodes the player QR URL into this 16-byte binary UUID before sending it over the node bus.
     - `type = 1`: Binary player/token record (`payload[0] == 1`, two 16-byte UUIDs at `+4` and `+20`).
     - `type = 3`: Plain ASCII string (`0x51a404`), used for **Guided Setup / Registration** QR codes (`REG:T:ETH;U:<32-hex-chars-no-dashes>;`) and Wi-Fi setup QR codes (`WIFI:...`).

---

## 2. Where We Are Currently (Implemented & Verified)

### Implemented Files
- **[tools/spike2_emu/icshim.c](./tools/spike2_emu/icshim.c)** (compiled to `$ROOT/lib/icshim.so` via [build.sh](./tools/spike2_emu/build.sh), tracked in [padpath.sh](./tools/spike2_emu/padpath.sh) and [ensurebuild.sh](./tools/spike2_emu/ensurebuild.sh)):
  - Preloaded **only** into `/games/<title>/conagent`.
  - Intercepts `curl_easy_setopt(CURLOPT_URL)` to redirect `api.sternpinball.io` (both HTTPS and `:8345` time sync) and `logs.us-west-1.amazonaws.com` to `PAD_IC_URL` (default `http://127.0.0.1:<18443+PAD_SLOT>`), avoiding root port-443 conflicts and OpenSSL 1.0.0/CA compatibility issues while preserving every title's native `conagent` binary protocol.
  - Drops `CURLOPT_INTERFACE` when `PAD_IC_URL` is loopback so `libcurl` does not fail binding `eth0` for `127.0.0.1`.
  - Guards `ifup`/`ifdown` in `system()` so `conagent` never tears down WSL's real `eth0`.
- **[tools/spike2_emu/icserver.py](./tools/spike2_emu/icserver.py)**:
  - Zero-dependency Python 3 `ThreadingHTTPServer` implementing the local private Insider Connected REST API.
  - Persistent JSON state store (`$PAD_HOME/spike2-vpx-ic/state.json`) for registered machines, local players (seeded with `PLAYER1`), Home Team roster, sessions, player properties, achievements, high scores, and MOTD.
  - Pure-Python PNG avatar generator (`/cdn/avatars/<rgb>.png`) and `/speedtest` endpoint.
  - Local control endpoints: `GET /__local/status`, `GET/POST /__local/players`, and `POST /__local/scan_qr` (writes to `/dump/padqr`).
- **[tools/spike2_emu/hwshim.c](./tools/spike2_emu/hwshim.c)**:
  - Guards `ifup`/`ifdown` in `shim_system()` when `PAD_INSIDER=1`.
  - Allows read-only `/bin/mount > /tmp/xs` queries to run (no longer swallowed by `PAD_FAKE_MOUNT`) and appends `/dev/mmcblk2p1 on /connectivity type ext4 (rw,relatime,data=ordered)`.
  - Answers `/sbin/hdparm -g /dev/mmcblk2` (and `mmcblk0`) with valid 16 GB geometry (`sectors = 31116288`).
  - Answers `/bin/ping -c 1` with `1 packets transmitted, 1 packets received, 0% packet loss` so Guided Setup works even completely offline.
  - Upgrades zero-serial (`serial=0`) wildcard EEPROM cabinet identity records in `nv_ident_seed()` to a deterministic non-zero serial per title (e.g., `555653` → `SPI-ZIL-555653` / `555653-T7-A8A8A8A8A8A8`).
  - Emulates the Node 4 QR Scanner (`0x11` status bits, `0xf2 0x00` reader info, `0xf2 0x05` length+type, `0xf2 0x06` chunked readout, `0xf2 0x03`/`0x04` ack/clear), polling `/dump/padqr` for both `UUID:<uuid>` (decoded to 16-byte binary `type=0`) and `REG:`/`WIFI:` ASCII strings (`type=3`).
- **[tools/spike2_emu/run_game.sh](./tools/spike2_emu/run_game.sh)** & **[tools/spike2_emu/vpx_machine_data.sh](./tools/spike2_emu/vpx_machine_data.sh)**:
  - Mirrors host `/sys/class/net/eth0` attributes (and real MAC into `HW_OCOTP_MAC0`/`MAC1`) into `$R/sys/class/net/eth0`.
  - Populates `$R/run/resolv.conf` from host `/etc/resolv.conf`.
  - Mounts persistent `/connectivity` (per-title under `PAD_VPX_PERSIST=1`), stubs `/dev/mmcblk2` & `/dev/mmcblk2p1`, and seeds `/connectivity/EULA` + subdirectories.
  - Launches `/games/<title>/conagent` with `LD_PRELOAD=/lib/icshim.so` inside the guest PID namespace (in both `chroot` and `PAD_PIVOT` modes) so it exits cleanly with `./game`.
- **[tools/spike2_emu/watch.sh](./tools/spike2_emu/watch.sh)**, **[tools/spike2_emu/alive.sh](./tools/spike2_emu/alive.sh)**, **[tools/spike2_emu/killgame.sh](./tools/spike2_emu/killgame.sh)**:
  - Per-slot `PAD_IC_PORT` (`18443 + PAD_SLOT`) and `PAD_IC_URL`.
  - Keeps Node 4 out of `PAD_NB_SILENT` when `PAD_INSIDER=1`.
  - Automatically starts `icserver.py` alongside the run, counts `icserver.py` and `conagent` in `alive.sh`, and cleans both up in `watch.sh` teardown and `killgame.sh`.

### Verified Live on `godzilla_le` 1.16.0
- `icshim.so` and `hwshim.so` compile cleanly with zero warnings.
- `watch.sh` starts `icserver.py`, `conagent`, and `game` cleanly, and `alive.sh` reports `0 (clean)` after teardown.
- `godzilla_le` Service Menu (`NET → STATUS`) live screenshots confirmed:
  - **Connection Type**: Wired (`eth0`), real WSL IP & MAC (`00:15:5D:06:9E:25`)
  - **Hostname / Serial**: `SPI-ZIL-555653` (`555653-T7-A8A8A8A8A8A8`)
  - **MicroSD card**: Found 15 GB (`/connectivity` accepted without formatting loop)
  - **QR Scanner**: `1.42.0 - VPX-QR - 1.00`
  - **IC Agent**: `1.0.16`
  - **Server**: Online (`wibbly_wobbly_timey_wimey` + `api-token-auth` + `game_auth` all succeeded; `game.log` reported `The CA reports that the server is responding again.`; live `PAD_PEEK` of `NetConnection` at `0x7bc0b8` showed status `0x2f`, `valid_game_number=1`, `online=1`).
- Live Node 4 QR delivery confirmed (`[qr] scan delivered and acknowledged by game`) for both `REG:T:ETH;U:...;` (`type=3`, advancing Guided Setup to `"Keep current Ethernet connection"`) and `UUID:...` (`type=0`).

---

## 3. Steps Remaining to Achieve Full End-to-End Local Insider Connected

### Local play on Godzilla 1.16.0

Persistent VPX launches of the verified `godzilla_le` build register automatically against the bundled local server. The emulator saves the returned UUID in its EEPROM file. The game and its native agent use that UUID on subsequent boots. Local mode leaves existing native registrations in place. Set `PAD_IC_PROVISION=0` to skip automatic registration.

Once the table reaches attract mode, queue a scan for the built-in `PLAYER1` profile. For rig slot 1, run this in PowerShell. The local API port is `18443 + PAD_SLOT`.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18444/__local/scan_qr -ContentType application/json -Body '{}'
```

The game shows the player profile and avatar. Press Start to play under that profile. To scan a different local profile, send its `user_uuid` in the JSON body.

The WSL verification run signed in `PLAYER1`, played three balls, and saved the game's native session start, score updates, and final score of 27,850,000 under the same session UUID.

### Factory setup and diagnostics

- Two headless boots reached the local server. The native agent completed time sync and token authentication, then received HTTP 404 with a zero machine UUID. The connectivity mount check ran successfully, and the game acknowledged both registration and player-login QR payloads.
- The game shows “This machine has an invalid Factory Config” in the Insider Connected service menu. **Utilities → Start Guided Setup** opens, with Networking and Insider Connected disabled. This happened with both the persistent VPX save and the earlier slot-local save. The emulated EEPROM has an empty factory-data region and the guest has no factory key file. The cabinet identity already has a nonzero serial.
- The local server now returns HTTP 404 for an unknown UUID and only creates new machine records through explicit registration. Existing saved machine records still load. Registration keys on serial and model so titles sharing a host NIC can register independently. HTTP tests cover registration, server restart, QR queueing, player authentication, and the session lifecycle.
- The emulator uses local provisioning for this build. The game's factory setup screens still require the cabinet's Factory Config.

1. **Verify the cabinet Guided Setup path and Home Team login**
   - Confirm the Guided Setup `Keep current Ethernet connection` confirmation step completes `POST /api/v3/game/game_register/`, writes the returned `machine_uuid` to `/data/nv/<title>/`, and transitions subsequent boots to `GET /api/v3/game/game_auth/?machine_uuid=<real-uuid>` (`200 OK`).
   - Verify the exact response schemas (adjusting `icserver.py` if `game.log` flags any field mismatch) for:
     - `POST /api/v3/game/game_register/`
     - `GET /api/v3/game/game_achievement_descriptors/`
     - `POST /api/v3/game/player_auth/` (both QR scan login and Home Team left-flipper login)
     - `POST /api/v3/game/session_start/`, `session_update/`, `session_end/`
     - `GET /api/v1/game/game_configuration/` and `POST /api/v2/game/heartbeat/`
   - Optionally add an automatic first-boot registration helper (or pre-seeded NVRAM / one-click "Register this table" button) so players do not have to manually navigate `NET → INSIDER → Guided Setup` for every new title.

2. **Achievement Descriptors & Local Progression**
   - Decide how `icserver.py` supplies `achievement_descriptors` per title (either returning the game's built-in/extracted achievement list if present on the card or a local per-title catalog) so achievements pop on screen and persist in `state.json`.
   - Verify avatar PNG download via `/cdn/avatars/<rgb>.png` renders on the player login banner and in-game HUD.

3. **Windows Launcher & VPX Integration (`Spike2Vpx.pyw`, `padlaunch.py`, `spike2_vpx/`)**
   - Add a **Local Insider Connected** toggle (and optional custom private server URL for LAN/community servers) to the **Settings** tab in [Spike2Vpx.pyw](./Spike2Vpx.pyw) and wire `PAD_INSIDER` / `PAD_IC_URL` through [padlaunch.py](./tools/spike2_emu/vpx/padlaunch.py).
   - Add a local **Player Profiles / Home Team** editor (username, initials, avatar color, UUID) backed by `icserver.py`'s `/__local/players` API (or shared state file).
   - Add a **"Scan Insider QR"** button / hotkey (and optional webcam QR reader) that posts to `/__local/scan_qr` for the active rig slot so players can scan into a running VPX table without leaving Windows.

4. **Multi-Title Compatibility & Automated Tests**
   - Smoke-test on at least one second title (e.g., `foo_fighters_pro` or `deadpool_pro`) to confirm model-code extraction, `conagent` version compatibility, and `/connectivity` handling generalize beyond `godzilla_le`.
   - Add focused `pytest` unit tests under `tests/` covering `icserver.py` endpoints & persistence, `icshim.c` URL rewriting logic, and `padlaunch.py` Insider Connected env wiring, and run the full existing test suite to confirm zero regressions.
   - Clean up temporary inspection artifacts (`/tmp/conagent_inspect`, `/tmp/game_inspect`, `/tmp/ic_*`) and update [README.md](./README.md) with user-facing documentation for Local Insider Connected.
