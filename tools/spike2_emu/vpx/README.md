# Visual Pinball X kit

`padvpx.py tables` lists the bundled SPIKE 2 table maps. Run
`padvpx.py patch <table.vpx>` on a matching table to create a separate
`(PAD)` copy (and merge hand-edited `(PAD)` tables via `vpxmerge.py`, including
`builds_on` tables such as `turtles_le_glider`). The kit writes the associated
`PADSPIKE2.vbs` into the output folder when needed.

Use the [Setup window](../../../Docs/User-Guide.md#set-up) to register the bundled
`Spike2Vpx.Controller` (Pinball Asset Decryptor's is `PAD.Controller`;
`controller_id.py` explains why this one has its own). On Windows with UnSpike,
`Play-Spike2Vpx.ps1` invokes `play_spike2.py` and `native_session.py` to launch
`s2v-engine.exe` directly, stage and prune cached prepared tables in
`native-tables`, pass `--perf-log` / `--software-video` options, and stop the
runtime cleanly when VPX exits.
