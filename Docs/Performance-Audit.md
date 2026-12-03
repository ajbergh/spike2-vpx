# SPIKE 2 VPX performance audit

These are the original findings from the review of [commit `bc53b7ce9`](https://github.com/ajbergh/spike2-vpx/tree/bc53b7ce944d2822b2a0f82d252c474837965c17), before the performance fixes.

## Controller calls cross a process boundary

VPX scripts create `Spike2Vpx.Controller`, a Python COM server registered through `LocalServer32`. Each scalar automation call is synchronous, even when no game is running.

With Windows VBScript and pywin32 312, the same controller took about **2 µs per call in-process** and **0.88–0.91 ms across processes** on the audit host. Those figures are medians of five batches per operation and cover switch reads and writes, `Lamp`, `GetMech`, and empty lamp and solenoid polls. The benchmark excluded COM activation, VPX, and WSL. At the separately reported **0.19 ms per call**, eight calls in one tick take **1.52 ms**, about 18% of the 120 Hz frame budget. [Table script](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/PADSPIKE2.vbs#L145) · [COM registration](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/padcontroller.py#L3859)

## Gameplay findings

### High priority — A switch write can stall VPX on WSL I/O

`Controller.Switch` writes to and flushes the helper's stdin while holding `_input_lock`. Reconnect closes the old transport under the same lock and can wait for a subprocess. Injecting a **75 ms pipe flush** held the switch setter for **75.6 ms**. Move pipe I/O and transport teardown off the synchronous COM path while preserving edge order and replaying held levels during handoff. [Switch setter](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/padcontroller.py#L3055) · [Pipe write](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/padcontroller.py#L1265) · [Reconnect](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/padcontroller.py#L2805)

### High priority — Diagnostic counters trigger full decodes under a shared lock

The WSL helper diffs the whole 16 KB block. Any pushed change can make Windows scan 1,536 lamp slots and 256 coils, plus mapped cabinet outputs, while holding the lock used by synchronous COM readers. Feeding **200 counter-only updates** through the real link parser caused **200 full decodes and zero new lamp rows**. Filter updates to the state VPX and cabinet outputs consume, preserve coil expiry deadlines, and hold the lock only while publishing the result. [WSL diff](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/padlink.py#L164) · [Windows poll](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/padcontroller.py#L3533) · [Locked reads](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/padcontroller.py#L3762)

### High priority — Coil polling repeatedly scans the alias map

The poll resolves each coil's primary number by building the full alias list, then rebuilds the list to publish the coil state. A benchmark-only alias index cut a synthetic Metallica poll from **1.14 ms to 0.70 ms**, about **39%**, with identical alias results. Rebuild the index when `GameName` or `PadSolenoid` changes the map. [Coil loop](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/padcontroller.py#L3634) · [Alias lookup](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/padcontroller.py#L3692)

### Medium priority — Generated table scripts poll and resend unchanged state

Metallica calls `GetMech` on a 10 ms timer even when the magnet mode is stable. Its separate `PadSync` timer sends at least nine switch writes plus drop targets in one burst roughly every two seconds. At **0.19 ms** per call, that burst takes **at least 1.71 ms** before the drop targets. The transport deduplicates unchanged levels after the COM call. Batch switch updates and include mechanism changes in the state response the script already requests. [Metallica timers](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/metallica_spike.vpxmap.json#L212) · [Switch burst](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/patch_metallica_spike.py#L301) · [Magnet timer](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/patch_metallica_spike.py#L340)

## LCD and launch findings

### Native LCD reads the full framebuffer synchronously

`glReadPixels` pulls the full framebuffer onto the CPU before resizing it to 640×360. At the default 1360×768, that is about **4 MiB per capture** for a **0.66 MiB output frame**, up to about 20 times a second. File writing happens on a worker, while GPU readback stays on the render thread. Periodic frame spikes were a hypothesis from the code review. Scale on the GPU and use asynchronous readback. [Render path](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/padglhost.c#L5296) · [Default resolution](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/watch.sh#L355)

### Native LCD copies the table and asset trees on every launch

Before starting the game, the launcher stages a new VPX copy and recursively copies adjacent folders such as `pupvideos`, `music`, `assets`, and `pinmame`. Startup I/O can scale with the size of a shared table installation. Cache the prepared table and reuse assets where VPX's path rules allow. [Launch preparation](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/tools/spike2_emu/vpx/play_spike2.py#L77) · [Player launch sequence](https://github.com/ajbergh/spike2-vpx/blob/bc53b7ce9/spike2_vpx/player.py#L598)

## Measurement limits

The bridge measurements used synthetic state. The audit verified the LCD and launch paths from source. It did not measure live VPX frame times or WSLg GPU stalls.

## Second pass

This pass used [commit `475580127`](https://github.com/ajbergh/spike2-vpx/tree/4755801270e04ef19101a2c3aa8d2325389f8137), which already contained the first round of fixes, as the baseline.

- **Coil changes still decoded 256 drives and rules one at a time.** The bridge now unpacks the drive and rule planes in bulk and converts tick durations when a coil fires. Separate pulse and hold rounding and the flipper fallback for older shims are preserved. [Coil polling](../tools/spike2_emu/vpx/padcontroller.py)
- **Unrelated lamp updates rebuilt cabinet light-strip outputs.** A 24-part configuration produces 384 DOF event slots across both sides. The bridge now reevaluates strip colours when their source LED banks change, reuses unchanged output and logging state, and replays the current values when a DOF or B2S host is attached. [Cabinet polling](../tools/spike2_emu/vpx/padcontroller.py) · [Strip output](../tools/spike2_emu/vpx/padcabinet.py)
- **A sparse WSL LED delta still scanned the affected plane chunk by chunk.** The helper now compares eight chunks at a time and drills down into changed windows. It preserves the transmitted ranges, including runs crossing a window boundary and partial tails. [WSL delta encoder](../tools/spike2_emu/padlink.py)

| Synthetic workload | Before | After |
| --- | ---: | ---: |
| Metallica poll with one coil changing | 493.13 µs | 210.85 µs |
| Metallica poll with an unrelated lamp changing and 24-part cabinet strips enabled | 657.98 µs | 133.90 µs |
| Metallica poll with 24-part cabinet strips animating | 667.90 µs | 467.31 µs |
| Encode a sparse high-LED-plane delta | 47.56 µs | 8.04 µs |
| Encode a dense high-LED-plane delta | 35.53 µs | 21.18 µs |

The timings are medians of seven batches on the Windows audit host. Each bridge batch ran 350 synthetic updates through `RigLink.feed` and the poll, with a stub DOF output when enabled. Each encoder batch ran 3,000 calls. These tests isolate bridge and encoder work. Live VPX frame times, WSL scheduling, and cabinet hardware remain unmeasured.

The Windows regression suite passed with **281 tests passed, 10 skipped, and 90 passing subtests**. The old and new implementations also agreed on **600 randomized LED deltas, 600 coil snapshots across old and current shim versions, and 300 cabinet strip layouts**. Added regression tests cover delta window boundaries, pulse timing, legacy flipper rules, strip cache invalidation, and replay to a replacement B2S host.

## Final review

Cabinet strips now reuse their decoded logging state when the cabinet's DOF output stays the same. With 24 parts per side and a simulated B2S host, alternating red levels of 251 and 255 reduced median CPU time per poll from **938 µs to 688 µs** across nine 500-poll batches. Alternating between different DOF brightness steps took **1,375 µs per poll** in both versions. Both workloads produced identical B2S event sequences and decoded logging state. [Strip polling](../tools/spike2_emu/vpx/padcontroller.py)

Table migration now preserves customized Metallica drop-target switch logic and only batches the mechanism reads in the generated Metallica and Rush timers. Batman falls back to scalar reads when a switch batch fails. The Windows VBScript smoke test injected that failure after a successful batch and verified the fallback. The compiled LCD harness also passed its scaling, deferred mapping, orientation, fallback, and graphics-state checks. Live cabinet DOF and VPX frame times were outside this test run. [Script migration](../tools/spike2_emu/vpx/padmigrate.py)

The Windows regression suite passed with **290 tests passed, 10 skipped, and 90 passing subtests**.
