#!/usr/bin/env python3
"""padsidecar.py - Spike2Vpx.Controller's Bridge for Visual Pinball on Linux.

On Windows, padcontroller.py is an out-of-process COM server, and every call
a table makes is a round trip into its Bridge. On Linux, the VPX plugin
(plugins/spike2) answers CreateObject("Spike2Vpx.Controller"). It starts this
process and makes the same round trips over its stdin and stdout, so the
Bridge (the map, the coil and lamp decoding, the switch holder, starting
and stopping the run) is the same code on both systems.

One request per line on stdin. Requests marked * get exactly one reply line
on stdout, and the rest get none (they are put in order with the replies, so
a switch set before a read is in effect for the read):

    game <title>             Controller.GameName = title
    run *                    Controller.Run: "ok", or "err <why>"
    stop *                   Controller.Stop: "ok" once the run is down
    pause <0|1>              Controller.Pause = level
    sw <n> <0|1>             Controller.Switch(n) = level
    swbatch <n> <v> ...      Controller.PadSwitchBatch Array(n, v, ...)
    framelamps <n> ...       Controller.PadFrameLamps: the lamps the table shows
    padsol <n> <node> <idx>  Controller.PadSolenoid(n) = Array(node, idx)
    note <text>              Controller.PadNote = text
    lamps *                  ChangedLamps: "<n> <v> <n> <v> ...", or ""
    sols *                   ChangedSolenoids, the same
    lampframe *              Controller.PadLampFrame: the framed lamps' changes,
                             as lamps; mechanisms are read with mech
    getsw <n> *              Controller.Switch(n): 0 or 1
    getsws <n> ... *         Controller.PadGetSwitches(Array(n, ...)): "0 1 ..."
    lamp <n> *               Controller.Lamp(n): the level
    sol <n> *                Controller.Solenoid(n): 0 or 1
    mech <n> *               Controller.GetMech(n)
    paused *                 Controller.Pause: 0 or 1
    running *                Controller.Running: 0 or 1
    status *                 Controller.PadStatus: one line of JSON

stdin's EOF (the plugin went away, VPX died) stops the run as Stop does.
Logging goes to padcontroller's log (padlaunch.LOG), never to stdout.
"""
import json
import os
import signal
import sys

os.environ.setdefault("PAD_VPX_NATIVE", "1")      # before padlaunch is imported
# The plugin's LCD frame file. The native session names its own in
# PAD_NATIVE_LCD for the engine; linux-engine/s2v-engine puts this one back.
if os.environ.get("PAD_NATIVE_LCD"):
    os.environ.setdefault("PAD_VPX_LCD", os.environ["PAD_NATIVE_LCD"])

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _replies():
    """A private copy of stdout for the replies. sys.stdout then goes to
    stderr, so a stray print anywhere in the rig cannot corrupt the protocol."""
    out = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return out


def _pairs(rows):
    return " ".join("%s %d" % (n, int(v)) for n, v in rows or ())


def serve(inp, out, bridge, log):
    def reply(text):
        out.write(text.replace("\n", " ") + "\n")
        out.flush()

    for line in inp:
        line = line.rstrip("\r\n")
        # text that may hold spaces (a table's path) comes tab-separated
        words = line.split("\t") if "\t" in line else line.split(" ")
        cmd, args = words[0], words[1:]
        try:
            if cmd == "sw":
                bridge.set_switch(int(args[0]), int(args[1]))
            elif cmd == "swbatch":
                if len(args) % 2:
                    raise ValueError("swbatch expects number and level pairs")
                for n, v in zip(args[::2], args[1::2]):
                    bridge.set_switch(int(n), int(v))
            elif cmd == "lampframe":
                # the plugin's arrays are numbers only: the "mech:<n>" rows
                # stay behind, and the table reads those with GetMech
                reply(_pairs(r for r in bridge.lamp_frame() or () if not isinstance(r[0], str)))
            elif cmd == "framelamps":
                bridge.frame_lamps = {int(n) for n in args}
            elif cmd == "getsws":
                reply(" ".join("%d" % bool(bridge.get_switch(int(n))) for n in args))
            elif cmd == "lamps":
                reply(_pairs(bridge.changed_lamps()))
            elif cmd == "sols":
                reply(_pairs(bridge.changed_solenoids()))
            elif cmd == "getsw":
                reply("%d" % bool(bridge.get_switch(int(args[0]))))
            elif cmd == "lamp":
                reply("%d" % int(bridge.lamp(int(args[0]))))
            elif cmd == "sol":
                reply("%d" % bool(bridge.solenoid(int(args[0]))))
            elif cmd == "mech":
                reply("%d" % int(bridge.get_mech(int(args[0]))))
            elif cmd == "game":
                bridge.set_game(" ".join(args))
            elif cmd == "pause":
                bridge.set_pause(int(args[0]))
            elif cmd == "padsol":
                bridge.own_solenoid(int(args[0]), (int(args[1]), int(args[2])))
            elif cmd == "note":
                log("table: %s" % " ".join(args))
            elif cmd == "paused":
                reply("%d" % bool(bridge.paused))
            elif cmd == "running":
                reply("%d" % bool(bridge.running))
            elif cmd == "status":
                reply(json.dumps(bridge.status()))
            # DOF (PADSPIKE2.vbs's PadDOFInit, a shadow script's
            # PadShadowDOFInit): the Bridge hosts it, as under COM
            elif cmd == "dofinit":
                rom, table, native_run = (args + ["", "", ""])[:3]
                reply("%d" % bool(bridge.dof_init(rom, table, native_run=native_run)))
            elif cmd == "shadowdofinit":
                native_run, legacy, rom = (args + ["", "0", ""])[:3]
                reply("%d" % bool(bridge.shadow_dof_init(native_run, legacy_player=legacy == "1", rom=rom)))
            elif cmd == "dof":
                bridge.dof_send((args[0] or "E")[:1], int(args[1]), int(args[2]))
            elif cmd == "doffinish":
                bridge.dof_finish()
            elif cmd == "b2sdof":
                bridge.b2s_dof(int(args[0]), int(args[1]))
            elif cmd == "manageddof":
                reply("%d" % bool(bridge.dof and bridge.dof.up))
            elif cmd == "run":
                try:
                    bridge.run()
                    reply("ok")
                except Exception as exc:                    # noqa: BLE001
                    log("run failed: %s" % exc)
                    reply("err %s" % exc)
            elif cmd == "stop":
                if bridge.running:
                    bridge.stop()
                reply("ok")
            elif cmd:
                log("sidecar: unknown request %r" % line.strip())
        except Exception as exc:                            # noqa: BLE001
            # a request that wanted a reply still gets one, or the plugin waits
            log("sidecar: %r failed: %s" % (line.strip(), exc))
            if cmd in ("lamps", "sols", "lampframe"):
                reply("")
            elif cmd in ("getsw", "lamp", "sol", "mech", "paused", "running",
                         "dofinit", "shadowdofinit", "manageddof"):
                reply("0")
            elif cmd == "getsws":
                reply(" ".join("0" for _ in args))
            elif cmd in ("status",):
                reply("{}")
            elif cmd in ("run", "stop"):
                reply("err %s" % exc)


def main():
    # Ctrl-C in VPX's terminal is VPX's to handle: the run stops when the
    # plugin closes our stdin (or asks "stop"), never halfway through by a
    # KeyboardInterrupt
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    out = _replies()
    import padcontroller
    bridge = padcontroller.Bridge()
    padcontroller.log("sidecar up (pid %d) for the VPX plugin" % os.getpid())
    try:
        serve(sys.stdin, out, bridge, padcontroller.log)
    finally:
        if bridge.running:
            padcontroller.log("sidecar: the plugin went away, stopping the run")
            bridge.stop()
        bridge.dof_finish()
        padcontroller._log_flush()


if __name__ == "__main__":
    main()
