# Research: Applicability of Docker VMM to SPIKE 2 VPX

**Date:** December 3, 2026  
**Source evaluated:** [XDA Developers — *Docker’s new custom VMM leaves WSL 2 in the dust, running Windows codebase searches up to 19.5x faster*](https://www.xda-developers.com/dockers-new-custom-vmm-leaves-wsl-2-in-the-dust-running-windows-codebase-searches-up-to-195x-faster/), [Docker — *Announcing Docker VMM GA* (Docker Desktop 4.101)](https://www.docker.com/blog/announcing-docker-vmm-ga/), and [Docker Docs — *Virtual Machine Manager / Docker VMM*](https://docs.docker.com/desktop/features/vmm/)

---

## Executive Summary

**Bottom line:** Docker VMM is **not a viable or beneficial replacement** for WSL 2 in **SPIKE 2 VPX**'s end-user architecture, and adopting it would degrade performance, compatibility, and ease of use.

While Docker VMM achieves dramatic speedups on **Windows-to-Linux bind-mount file I/O** (such as 19.5x faster large-repo search and 3.2x faster random reads from large files on Windows drives compared to WSL 2's 9P bridge), those gains apply strictly inside **Docker Desktop containers** and come with disqualifying trade-offs for `spike2-vpx`:

1. **No GPU acceleration on Windows:** Docker VMM does not support GPU passthrough (`--gpus` and WSLg's `d3d12` vGPU ICD are WSL 2-only). `padglhost` would fall back from hardware `d3d12` rendering (~914 fps benchmarked) to CPU `llvmpipe` (~214 fps), competing with `qemu-arm` for CPU cores.
2. **No WSLg windowing or `\\wsl.localhost` file access:** `spike2-vpx` relies on WSLg for non-BGFX/VR window presentation and on `\\wsl.localhost\SPIKE2-VPX\...` for the VPX 10.9 BGFX Native Stern LCD plugin (`PAD_NATIVE_LCD`), controller fallback polling, and managed card storage. Docker VMM explicitly cannot expose VM/container files via `\\wsl.localhost`.
3. **Severe ease-of-use and distribution regression:** Replacing built-in Windows WSL 2 (`wsl.exe --install --no-distribution`) with Docker VMM would require end users to install, run, license, and configure **Docker Desktop** (minimum 4 GB dedicated VM RAM, manual per-folder/per-drive **File sharing** whitelisting, and Windows Hypervisor Platform setup).
4. **`spike2-vpx` has already mitigated the 9P bottleneck directly:** Live gameplay I/O uses `wsl.exe` pipes (`padlink.py`) and localhost TCP (`playaudio.sh` / `padrelay.py`), builds/rootfs stay on native Linux ext4 (`PAD_ROOT` / `PAD_STAGE`), and slow 9P reads of SD-card `.raw` images are already bypassed via sparse used-block caching into Linux storage (`cardcopy.py` / `import_vpx_card.py`).

Docker VMM has **narrow developer-only applicability** (for contributors running Linux tests, builds, or searches inside a dev container mounted from a Windows checkout), though even there it cannot execute WSLg, `d3d12`, or `\\wsl.localhost` integration tests.

---

## 1. What Docker VMM Is (and Is Not)

Docker VMM reached General Availability in **Docker Desktop v4.101** (released Nov 30 / Dec 1, 2026). It is Docker's proprietary, container-optimized Virtual Machine Manager:

- **Underlying hypervisor:** On Windows x86_64, it creates an isolated Linux VM via **Windows Hypervisor Platform (WHP)** and **Virtual Machine Platform** (no ARM64 Windows support).
- **Primary strengths (per Docker benchmarks vs. WSL 2):**
  - **Eliminates the 9P bridge penalty on Windows bind mounts:**
    - Initial large codebase search (`PostHog` repo): **19.5x faster** than WSL 2 (2.4 min → 7.4 s).
    - `git worktree add`: **6.8x faster** than WSL 2.
    - Many small files / metadata operations (`npm install`-like): **4.6x faster** than WSL 2.
    - Random reads from a large file on a Windows drive: **3.2x faster** than WSL 2.
    - Mixed random reads/writes on a Windows drive: **2.1x faster** than WSL 2.
  - **Container-internal disk (`DockerDesktop.raw`):** **2.1x faster** random reads and **1.3x faster** random writes than WSL 2.
  - **Dynamic memory reclamation:** Returns idle memory to Windows when containers stop (matching WSL 2's reclamation behavior, unlike Hyper-V's static allocation), while maintaining a full Hyper-V-style VM boundary.
- **Explicit constraints & non-features ([Docker Docs](https://docs.docker.com/desktop/features/vmm/), [Docker WSL Docs](https://docs.docker.com/desktop/features/wsl/#use-docker-from-wsl-distributions-with-docker-vmm)):**
  - **Not a standalone Windows subsystem or embeddable VMM SDK:** It ships exclusively inside Docker Desktop and is coupled to the Docker Engine / Docker Desktop GUI and daemon.
  - **No GPU passthrough on Windows:** Docker explicitly states GPU support (`--gpus` / NVIDIA GPU-PV / CDI) is *only* available with the WSL 2 backend.
  - **No WSLg / desktop GUI integration:** Docker VMM runs a headless container VM.
  - **Strict host bind-mount allowlist:** Containers can only mount directories explicitly added in **Settings → Resources → File sharing** (empty by default; newly connected drives require manual UI addition and an **Apply & restart**).
  - **No `\\wsl.localhost` access & limited WSL interop:** Cannot bind-mount files inside WSL distros (`\\wsl.localhost`), exposes no Docker socket inside WSL distros, and allocates a separate VM alongside any active WSL 2 VM (requiring at least **4 GB** RAM for Docker VMM alone).
  - **Windows bind-mount edge case:** Creating Unix domain sockets in a bind-mounted directory fails with `EINVAL` if the full Windows path exceeds 107 bytes.

---

## 2. How `spike2-vpx` Uses WSL 2 Today

A review of the repository shows that `spike2-vpx` is deeply integrated with WSL 2's specific kernel, graphics, IPC, and filesystem features rather than generic containerization:

| Subsystem | Current WSL 2 Implementation | Key Files |
| :--- | :--- | :--- |
| **Setup & Distro Lifecycle** | Enables `VirtualMachinePlatform` + runs `wsl.exe --install --no-distribution`, imports private `pad-runtime-full.tar.gz` via `wsl.exe --import SPIKE2-VPX ... --version 2`, verifies registration via `HKCU\...\Lxss` without booting WSL. | [installer/setup_spike2_wsl.ps1](../installer/setup_spike2_wsl.ps1), [spike2_vpx/runtime.py](../spike2_vpx/runtime.py), [spike2_vpx/wsl_up.py](../spike2_vpx/wsl_up.py), [spike2_vpx_setup.py](../spike2_vpx_setup.py) |
| **ARM Execution** | Registers an ARM ELF `binfmt_misc` handler (`F` flag) with static `qemu-arm` inside `SPIKE2-VPX`, then `chroot`s into the extracted Stern OS rootfs (`~/spike2root`) or per-slot `overlayfs` (`padslots/N/root`). | [tools/spike2_emu/vpx_arm_exec.sh](../tools/spike2_emu/vpx_arm_exec.sh), [tools/spike2_emu/rootfs.sh](../tools/spike2_emu/rootfs.sh), [tools/spike2_emu/padpath.sh](../tools/spike2_emu/padpath.sh) |
| **GPU & Display (WSLg)** | `padglhost.c` replays `#version 300 es` OpenGL ES via Mesa `GALLIUM_DRIVER=d3d12` (`/usr/lib/wsl/lib/libd3d12core.so`) with DXCore GPU selection (`gpupick.py`), presenting X11 windows through WSLg (`/mnt/wslg/.X11-unix` / `msrdc.exe` RAIL proxy). | [tools/spike2_emu/padglhost.c](../tools/spike2_emu/padglhost.c), [tools/spike2_emu/watch.sh](../tools/spike2_emu/watch.sh), [tools/spike2_emu/gpupick.py](../tools/spike2_emu/gpupick.py) |
| **Native Stern LCD (VPX 10.9 BGFX)** | `padglhost.c` writes 20 fps frames to `/dev/shm/...` (`PAD_NATIVE_LCD`), read from Windows by the C++ VPX plugin (`CreateFileW` / `ReadFile`) over `\\wsl.localhost\SPIKE2-VPX\...`. | [plugins/spike2lcd/spike2lcd.cpp](../plugins/spike2lcd/spike2lcd.cpp), [tools/spike2_emu/vpx/padlaunch.py](../tools/spike2_emu/vpx/padlaunch.py) |
| **Gameplay I/O (Switches/Lamps/Coils)** | `Spike2Vpx.Controller` (`RigLink`) streams diffs from `padlink.py` over `wsl.exe` stdin/stdout pipes (2 ms poll), falling back to `\\wsl.localhost` + `swkeys.py` if the pipe drops. | [tools/spike2_emu/padlink.py](../tools/spike2_emu/padlink.py), [tools/spike2_emu/vpx/padcontroller.py](../tools/spike2_emu/vpx/padcontroller.py) |
| **Audio** | Bypasses WSLg's degraded PulseAudio hop (+16.4 dB residual distortion) via `padrelay.py` over localhost TCP (`127.0.0.1:45997+slot`) to Windows `padplay.py` (`sounddevice`). | [tools/spike2_emu/playaudio.sh](../tools/spike2_emu/playaudio.sh), [tools/spike2_emu/padrelay.py](../tools/spike2_emu/padrelay.py) |
| **SD-Card Images & Caching** | Mounts `.raw` partitions read-only with `fuse2fs` + `fusermount3`. To avoid slow Windows-drive `NTFS -> 9p -> fuse2fs` reads (79–177 s cold boot), `import_vpx_card.py` / `cardcopy.py` copy only used ext4 blocks into Linux storage. | [tools/spike2_emu/cardmount.sh](../tools/spike2_emu/cardmount.sh), [spike2_vpx/player.py](../spike2_vpx/player.py), [tools/spike2_emu/cardcopy.py](../tools/spike2_emu/cardcopy.py) |

---

## 3. Applicability Assessment

### A. Replacing WSL 2 as the Runtime Backend — **Not Applicable (Net Negative)**

1. **Loss of Hardware GPU Acceleration (`d3d12`):**
   - `padglhost.c` explicitly relies on WSLg's `/usr/lib/wsl/lib` `d3d12` Gallium driver to offload Stern GLES rendering to the Windows discrete GPU (`914 fps` vs. `214 fps` on CPU `llvmpipe`, with frame times dropping from `1.096 ms` on iGPU to `0.026 ms` on an RTX 5090).
   - Docker VMM provides **no GPU passthrough** on Windows. Running `padglhost` inside Docker VMM would force software `llvmpipe` rendering, increasing CPU load right alongside `qemu-arm` emulation and degrading frame pacing.

2. **Loss of WSLg Display & VR Capture Compatibility:**
   - Desktop windowed/borderless/region LCD modes (for VPX 10.8 and non-BGFX configs) and OpenGL VR (`CaptureTarget` in [tools/spike2_emu/vpx/vpx_lcd.py](../tools/spike2_emu/vpx/vpx_lcd.py)) depend on WSLg creating Windows-side RAIL proxy windows (`msrdc.exe`).
   - Notice how the upstream `pinball-asset-decryptor` macOS container path (`docker/padbox.sh`, referenced in `watch.sh` and `playaudio.sh`) had to work around running in a headless Docker VM: it requires `--security-opt seccomp=unconfined` (or custom seccomp profiles for user namespaces/`chroot`), lacks native GPU display windows, and had to pipe audio through `docker exec` because VM port forwarding stalled the stream (`PAD-1109`). Moving Windows users onto Docker VMM would trade native WSL 2/WSLg integration for those exact container workarounds.

3. **Breakage of `\\wsl.localhost` Bridges:**
   - `plugins/spike2lcd/spike2lcd.cpp`, `padcontroller.py` fallback reads, `bootprog.py`, `ballfeed.py`, and `player.py` (`\\wsl.localhost\SPIKE2-VPX\home\...` managed imports) all assume Windows processes can open Linux-side files over `\\wsl.localhost`.
   - Docker VMM isolates its VM filesystem (`DockerDesktop.raw`) and does not expose a `\\wsl.localhost` file share. Replicating `PAD_NATIVE_LCD` via a Windows-hosted shared folder would force 20 fps cross-VM writes + atomic `rename()` over host file sharing instead of Linux `/dev/shm` tmpfs.

4. **Worse Ease of Use & Installer Experience:**
   - Currently, a player runs the `SPIKE2-VPX-Setup` installer, approves a single UAC prompt for `VirtualMachinePlatform` + `wsl --install --no-distribution`, and the app imports `SPIKE2-VPX` silently with no third-party accounts or background tray apps.
   - Requiring Docker Desktop + Docker VMM would force every pinball cabinet user to:
     - Install Docker Desktop (~1–2 GB footprint, commercial licensing constraints for larger orgs, background Electron/daemon processes).
     - Enable `HypervisorPlatform` (requiring admin rights if using a per-user install).
     - Dedicate ≥ 4 GB RAM minimum to the Docker VM (and run two separate VMs if they also use WSL 2).
     - Manually whitelist every drive/folder holding `.raw` images or VPX tables in **Docker Desktop → Settings → Resources → File sharing**—breaking plug-and-play USB drives, secondary drives (`D:\`), and custom cache folders (`storage.py`).

### B. Solving the `.raw` SD-Card 9P Bottleneck — **Theoretically Relevant, Practically Moot**

The one benchmark in the XDA/Docker report that directly parallels a real `spike2-vpx` bottleneck is:
> *"Random reads from a large file: 3.2x faster than WSL 2 on Windows"*

In `spike2-vpx`, booting an uncached 8–16 GB `.raw` SD-card image sitting on a Windows drive through `NTFS -> 9p -> fuse2fs` has historically been slow (79–177 s to attract, vs. 9–36 s from WSL ext4). Inspecting an image (`player.py:inspect_image`) and importing/copying an image (`cardcopy.py`) also read across 9P.

However, Docker VMM is still the wrong tool to solve this for `spike2-vpx`:
- `spike2-vpx` **already eliminates 9P during gameplay** by importing/caching only used ext4 blocks sparsely onto the WSL 2 ext4 disk (`import_vpx_card.py` / `cardcopy.py`), after which Linux kernel page-cache hits are near-instant (measured `2.83 s -> 0.016 s` in `cardmount.sh`).
- Storing the extracted rootfs (`~/spike2root`) still **cannot** live on a Windows-shared mount regardless of how fast Docker VMM's `virtiofs` implementation is—`rootfs.sh` explicitly rejects `9p`, `drvfs`, and `virtiofs` because Linux symlinks (`ld-linux.so.3`), permissions, and `overlayfs` lower layers require a real Linux filesystem (`ext4`/`xfs`).
- Docker VMM's manual **File sharing** allowlist makes accessing arbitrary user-chosen Windows `.raw` folders harder, not easier.

### C. Developer & Contributor Workflows — **Situational Benefit Only**

If a contributor keeps their `spike2-vpx` checkout on a Windows NTFS drive (`C:\github\spike2-vpx`) and runs Linux-only tasks inside a Docker container (e.g., cross-compiling C components, running static analysis, or searching the codebase from inside a Linux container):
- Switching Docker Desktop on Windows to **Docker VMM** will make container-side `grep`/ripgrep searches, `git` operations, and builds against the bind-mounted Windows folder substantially faster (up to 19.5x for searches, 2.1x for builds/tests).
- **Important limitation for this repo:** Docker VMM cannot test WSL 2-specific integration (`wsl.exe`, `WSLg`, `d3d12` GPU rendering, `vpx_arm_exec.sh` host `binfmt_misc`, or `\\wsl.localhost` controller/LCD bridges), and enabling Docker VMM disables full WSL 2 integration (no Docker socket inside WSL distros). For day-to-day `spike2-vpx` Linux work, keeping the repo or staging copy inside WSL 2's ext4 filesystem remains faster and tests the actual target environment.

---

## 4. Better Ways to Improve Performance & Ease of Use Within WSL 2

Rather than adopting Docker VMM, `spike2-vpx` can get similar or greater benefits natively inside WSL 2 with zero new external dependencies:

1. **Eliminate the remaining `\\wsl.localhost` 9P hop for Native Stern LCD (`PAD_NATIVE_LCD`):**
   - Today, `padglhost.c` writes 20 fps RGB frames to `/dev/shm/...` and `plugins/spike2lcd/spike2lcd.cpp` polls that path every 15 ms over `\\wsl.localhost` (`CreateFileW` + `ReadFile`).
   - Following the pattern already proven by `playaudio.sh` (`padrelay.py` over `127.0.0.1` TCP) and `padcontroller.py` (`padlink.py` over `wsl.exe` pipes), streaming LCD frames over localhost TCP or a `wsl.exe` pipe/shared socket removes 9P file-open/rename overhead per frame completely.

2. **Adopt XFS `reflink` deduplication for the user card cache (upstream PAD pattern):**
   - `tools/spike2_emu/cardmount.sh` and `cardstore.ps1` document upstream PAD's `pad-cardcache.vhdx` / `storededupe.py` approach (XFS with `FIDEDUPERANGE` block sharing), which saves ~56% disk space across Pro/LE/custom builds of the same title while keeping all reads off 9P on native Linux storage.
   - `spike2-vpx` currently uses `SPIKE2-VPX`'s `ext4.vhdx` (or a Windows NTFS sparse folder when a custom cache location is set in the installer). Adding optional XFS VHDX caching or ensuring `import_vpx_card.py` is used even when custom cache drives are selected keeps fast native Linux I/O without filling `C:`.

3. **Leverage WSL 2's built-in memory reclamation (`.wslconfig`):**
   - One of Docker VMM's headline features—returning unused Linux VM RAM back to Windows—is already supported in modern WSL 2 via `autoMemoryReclaim=gradual` (or `dropcache`) in `%UserProfile%\.wslconfig`, without needing a second VM or Docker Desktop.

4. **Pre-cache / overlap card inspection & rootfs prep:**
   - Avoiding repeated `wsl.exe` cold invocations during setup/library actions (as `spike2_vpx/wsl_up.py` already does via registry reads) and keeping `PAD_STAGE` / `PAD_ROOT` strictly on WSL ext4 preserves native Linux I/O performance without user configuration.
