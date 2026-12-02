# Visual Pinball X kit

`padvpx.py tables` lists the bundled SPIKE 2 table maps. Run
`padvpx.py patch <table.vpx>` on a matching table to create a separate
`(PAD)` copy. The kit writes the associated `PADSPIKE2.vbs` into the output
folder. Godzilla LE uses `godzilla_le.vpxmap.json` and the Godzilla patcher.

Use the [Setup window](../../../Docs/User-Guide.md#set-up) to register the bundled
`Spike2Vpx.Controller` (Pinball Asset Decryptor's is `PAD.Controller`;
`controller_id.py` says why this one has its own). Use `Play-Spike2Vpx.ps1` to
start the game before opening the table and to stop the game when VPX exits.

If the WSL link drops and Windows can still read the runtime's files, the
controller keeps polling the files and sending switches through its fallback.
It retries the link after five seconds, with a maximum delay of one minute
between attempts.
The held switch states transfer to the replacement link when it reconnects.
