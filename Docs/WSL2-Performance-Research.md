# WSL-Native Performance & Ease-of-Use Research

**Project:** SPIKE 2 VPX (`spike2-vpx`)  
**Date:** December 3, 2026  
**Context:** Follow-up to the [Docker VMM applicability review](Docker-VMM-Research.md).

---

These are project-specific opportunities, not a way to reproduce Docker VMM's benchmark results. The main performance win already available to users is keeping Linux-side card data and the emulated root filesystem on WSL's Linux filesystem. Other changes below need measurement or add operational complexity; none should be described as a proven speedup yet.

## Native Stern LCD transport — loopback TCP push with automatic file fallback

The Windows launcher ([play_spike2.py](../tools/spike2_emu/vpx/play_spike2.py)) creates a per-run directory under `/dev/shm` via the distro share; `padglhost.c` previously wrote each completed frame (`0.047` s capture interval, up to ~21.3 fps) via a temporary file and rename, and the Windows `Spike2LCD` plugin opened `PAD_NATIVE_LCD` with `CreateFileW`, read the frame, closed it, and repeated every 15 ms (~67 cross-VM file opens/s). See [padglhost.c](../tools/spike2_emu/padglhost.c), [padlcdstream.h](../tools/spike2_emu/padlcdstream.h), [play_spike2.py](../tools/spike2_emu/vpx/play_spike2.py), [padlaunch.py](../tools/spike2_emu/vpx/padlaunch.py), and [spike2lcd.cpp](../plugins/spike2lcd/spike2lcd.cpp).

- **Why switch transport:** A WSL-side TCP listener and Windows plugin client remove both the ~67/s cross-OS 9P file opens/reads (plus 0–15 ms polling jitter) and the per-frame `/dev/shm` temp-file write/rename while connected. The existing audio relay is a proven precedent: Windows connects to a Linux loopback listener via `127.0.0.1` in WSL's default NAT mode (`localhostForwarding=true` by default in `.wslconfig`). See [Microsoft's WSL networking guide](https://learn.microsoft.com/windows/wsl/networking) and [WSL configuration reference](https://learn.microsoft.com/windows/wsl/wsl-config).
- **Expected payload:** At 640 × 360 RGB and ~20–21.3 frames/s (`0.047` s cadence), the stream is about 13.2–14.0 MiB/s (13.8–14.7 MB/s) before TCP overhead, well within loopback throughput.
- **Implemented design & constraints:** `padlcdstream.h` binds an ephemeral loopback port (`127.0.0.1:0`), publishes `<PAD_NATIVE_LCD>.port` atomically, and pushes only the latest `padlcd_frame` packet over TCP (`TCP_NODELAY`, `MSG_NOSIGNAL`, bounded 250 ms send timeout) without queueing stale frames or rewriting `lcd.rgb` while a client is attached. `spike2lcd.cpp` discovers `<PAD_NATIVE_LCD>.port`, connects with non-blocking timeout and stop-token-aware `select()`, and automatically falls back to the existing `CreateFileW`/`ReadFile` poll when `.port` is absent, localhost forwarding is disabled, or `PAD_NATIVE_LCD_TRANSPORT=file` is set (for A/B benchmarking). A `wsl.exe` stdin/stdout pipe remains less direct because the plugin runs inside VPX and does not inherit a dedicated WSL helper's pipes.

## XFS/reflink cache — promising for disk capacity, not an automatic I/O upgrade

There is already partial XFS/reflink support in the runtime tooling: [cardmount.sh](../tools/spike2_emu/cardmount.sh) can use a mounted `/mnt/wsl/padcache`, and the repository contains [storededupe.py](../tools/spike2_emu/storededupe.py), [storexfs.sh](../tools/spike2_emu/storexfs.sh), and [cardstore.ps1](../tools/spike2_emu/cardstore.ps1). However, the ordinary app setup in [storage.py](../spike2_vpx/storage.py) only configures a Windows cache folder; it does not provision or attach that XFS VHDX. With first-load caching enabled, the app imports to WSL via `import_vpx_card.py` when no Windows cache folder is configured; a configured Windows cache instead uses `import_windows_card()` and sparse NTFS files. First-load cache copies likewise use the configured Windows path. See [player.py](../spike2_vpx/player.py) and the [storage guide](User-Guide.md#choose-storage-locations).

- **What an XFS VHDX could offer:** A separately managed, Linux-formatted volume on a user-selected host drive can keep card-cache reads on a native Linux filesystem while storing the distro's root filesystem and cache on separate virtual disks. Reflink deduplication could reduce storage for versions/builds with many identical 4 KiB blocks; it is primarily a capacity feature, not proof of faster game reads than ext4.
- **Do not transfer the upstream percentage:** `storededupe.py` describes an upstream PAD store with 431 GiB total versus 189 GiB unique (about 56% block sharing) across its combined library/cache/other card data. That is not a measurement of SPIKE 2 users' card caches. The actual SPIKE 2 corpus and retained cache policy must be measured before promising savings.
- **Costs and risks:** Making this a supported installer option requires VHDX creation, filesystem formatting, attach/mount/unmount and recovery, migration from existing imports, disk-space reporting, and fallback behavior when the volume is unavailable. Microsoft's [WSL disk-mount guide](https://learn.microsoft.com/windows/wsl/wsl2-mount-disk) documents VHD mounting and notes that attaching a disk requires administrator access. The existing scripts also need XFS support and `mkfs.xfs`; this is materially more setup than selecting a folder.
- **Recommendation:** Keep the default WSL ext4 cache as the low-friction native-I/O option. Consider an optional XFS VHDX only if real SPIKE 2 cache inventories show meaningful duplicated storage or users need the cache off the distro's backing drive. Before integrating, benchmark dedupe savings and launch/read performance against both default ext4 and the current Windows-folder option.

## `autoMemoryReclaim` — optional global WSL setting, not equivalent to Docker VMM

Current Microsoft documentation lists `autoMemoryReclaim` under the **experimental** `.wslconfig` settings, with `gradual` and `dropCache` modes. It reclaims Linux page cache; it is not a general guarantee that all unused memory held by a running WSL VM will immediately return to Windows. `.wslconfig` applies globally to WSL 2 distributions, not just `SPIKE2-VPX`; changing it requires restarting WSL. See [Microsoft's WSL configuration reference](https://learn.microsoft.com/windows/wsl/wsl-config).

The Windows launch script generated by [Player.export()](../spike2_vpx/player.py) notes that WSL may remain running after VPX closes and tells users they can run `wsl --terminate SPIKE2-VPX` when they want to free its memory. That explicit, per-distro action is more targeted than changing a global experimental setting. Reclaiming page cache can also make the next game or image access colder.

- **Recommendation:** Do not change `.wslconfig` from the installer or claim this is a project performance improvement. If users report sustained Windows memory pressure, document `autoMemoryReclaim=gradual` as an optional user-managed experiment and measure Windows memory return plus repeated-launch latency. Avoid recommending `dropCache` without evidence that its more immediate cache eviction is acceptable.

## Launch-time `wsl.exe` overhead & pre-caching

Re-reviewing `padlaunch.py` and `padpath.py` revealed a concrete, avoidable startup cost that did not require speculating about cold VM boots: a single launch previously spawned ~12–13 sequential `wsl.exe` processes (~150–250 ms each, ~2 s total before `watch.sh` starts), including:

- `padlaunch.distro()` running `wsl.exe -l -q` instead of checking Windows' `HKCU\Software\Microsoft\Windows\CurrentVersion\Lxss` registry keys (`registered()`).
- `padlaunch.account()` making two separate `wsl.exe` calls (`whoami`, then `getent passwd <user>`) and caching empty failures for the life of the process.
- `padpath.to_wsl_many()` calling `to_wsl()` once per distinct Windows folder (e.g., `RIG`, `BOARD`, card image, host/cache drive, and `win_python()` each triggering a separate `wsl.exe -e wslpath -u` round-trip).

Those redundant invocations are now eliminated by checking `registered()` first in `distro()`, fetching user and home directory in a single `account()` invocation, and batching multiple distinct uncached folders in a single `wsl.exe` call inside `padpath.to_wsl_many()` (pre-warmed from `Launch.start()`).

Separately, the image preparation path still inspects a `.raw` and runs `cardmount.sh --cache-check` without materializing the cache; `cardmount.sh` has a `--precache` mode, but the desktop app does not expose it.

- **Recommendation:** Capture a cold first-play timeline separating WSL startup, rootfs preparation, source-image inspection, card-cache copy, and game boot before adding a UI “cache now” action; pre-caching only moves copy work earlier and adds disk-space/cancellation UX. Keep `PAD_ROOT`/`PAD_STAGE` and the default card cache on the WSL Linux filesystem. Microsoft's [filesystem guidance](https://learn.microsoft.com/windows/wsl/filesystems) recommends storing Linux-workload files in the WSL filesystem for best performance.

## Practical priority

1. Keep the existing default WSL-ext4 path for card imports and first-load copies; clearly document that choosing a Windows cache folder trades native Linux I/O for space/location flexibility (done in [User-Guide.md](User-Guide.md#choose-storage-locations)).
2. Use the implemented Native LCD loopback TCP transport with automatic file fallback, and A/B benchmark it on target hardware with `PAD_NATIVE_LCD_TRANSPORT=file` vs. default.
3. Reduce redundant sequential `wsl.exe` invocations at launch via registry lookup, single-call `account()`, and multi-folder `wslpath` batching (implemented in [padpath.py](../tools/spike2_emu/padpath.py) and [padlaunch.py](../tools/spike2_emu/vpx/padlaunch.py)).
4. Measure real SPIKE 2 cache duplication and cold-launch timelines before adding VHDX lifecycle or pre-cache UX.
5. Treat `.wslconfig` memory reclamation as an optional, global user preference—not an app default or Docker VMM equivalent.
