"""Additional Native DOF routes derived from cabinet switch and motor states."""
import time

FIN_GEAR = 901
JAWS_FAN = 907
SHARK_UP_SWITCH = (9, 12)
RECORD_GEAR = 903
CLOCK_GEAR = 904
POLL_TITLES = {"jaws_le", "beatles", "rush_le"}


def load_switches(mapping, table_map):
    for number, switch in table_map.get("dof_only_switches", {}).items():
        if number == "_":
            continue
        number = int(number)
        if not 0 < number < 1000 or type(switch) is not int or not 0 < switch < 256:
            raise ValueError(f"Invalid DOF-only switch {number}={switch}")
        current = mapping.dof_switches.setdefault(switch, [])
        if number not in current:
            current.append(number)


class JawsOutputs:
    def __init__(self, host):
        self.host = host
        self.position = None
        self.gear_next = 0
        self.shark_up = None
        self.fan_next = 0

    def pulse(self, number):
        # The per-output DOF Min/MaxDuration effects give an ordered pulse
        # a bounded physical duration even if the emulator stops polling.
        self.host.send("E", number, 1)
        self.host.send("E", number, 0)

    def update(self, position, now):
        if self.position is not None and position is not None and position != self.position and now >= self.gear_next:
            self.pulse(FIN_GEAR)
            self.gear_next = now + 0.30
        self.position = position

    def update_fan(self, shark_up, now):
        if self.shark_up is False and shark_up is True and now >= self.fan_next:
            self.pulse(JAWS_FAN)
            self.fan_next = now + 1
        self.shark_up = shark_up


def release_record(bridge):
    state = getattr(bridge, "_native_dof_beatles", None)
    if state is None:
        return
    host, running = state
    if running and host.up:
        host.send_state("E", RECORD_GEAR, 0)
    bridge._native_dof_beatles = None


def poll_record(bridge, host, data):
    state = getattr(bridge, "_native_dof_beatles", None)
    if state is not None and state[0] is not host:
        release_record(bridge)
        state = None
    # Same test as PadRecordMotor: both off is idle, both on is not motion.
    running = bool(bridge._led_level(data, 8, 4)) != bool(bridge._led_level(data, 8, 5))
    if state is None or running != state[1]:
        host.send_state("E", RECORD_GEAR, int(running))
        bridge._native_dof_beatles = host, running


def poll_clock(bridge, host, data, coilmap):
    # Clock A and lift ramp B use separate channels on the same node.
    positions = tuple(coilmap.stepper(data, 10, axis) for axis in (0, 1))
    now = time.monotonic()
    previous = getattr(bridge, "_native_dof_rush", None)
    next_pulse = 0
    if previous is not None and previous[0] is host:
        _, old_positions, next_pulse = previous
        moved = any(before is not None and after is not None and before != after
                    for before, after in zip(old_positions, positions))
        if moved and now >= next_pulse:
            host.send("E", CLOCK_GEAR, 1)
            host.send("E", CLOCK_GEAR, 0)
            next_pulse = now + 0.30
    bridge._native_dof_rush = host, positions, next_pulse


def poll_jaws(bridge, host, data, coilmap, events):
    state = getattr(bridge, "_native_dof_jaws", None)
    if state is None or state.host is not host:
        state = bridge._native_dof_jaws = JawsOutputs(host)
    now = time.monotonic()
    if "E901" in events:
        state.update(coilmap.stepper(data, 9, 0), now)
    if f"E{JAWS_FAN}" in events:
        switch_id = bridge.sw_ids.get(SHARK_UP_SWITCH)
        shark_up = bool(bridge.mrg[switch_id]) if switch_id is not None and 0 < switch_id < len(bridge.mrg) else None
        state.update_fan(shark_up, now)



ADDITIONAL_MOTORS = {"john_wick_le", "godzilla_le"}
CAR_GEAR = 905
BUILDING_GEAR = 906


def car_end_switches(bridge):
    # The ROM sends the motor on node 9 via board commands 53/54. The shim
    # publishes the two end stops, not the board's physical motor waveforms.
    ids = [bridge.sw_ids.get((9, bit)) for bit in (3, 4)]
    if not all(sid is not None and sid < len(bridge.mrg) for sid in ids):
        return None
    return tuple(bool(bridge.mrg[sid]) for sid in ids)


def poll_additional_motors(bridge, data, coilmap, title, host, active):
    event = "E905" if title == "john_wick_le" else "E906"
    active = active and title in ADDITIONAL_MOTORS and event in getattr(host, "spike2_events", ())
    if not active or title != "john_wick_le":
        old_car = getattr(bridge, "_native_dof_car", None)
        if old_car is not None and old_car[2] and old_car[0].up:
            old_car[0].send_state("E", CAR_GEAR, 0)
        bridge._native_dof_car = None
    if not active or title == "john_wick_le":
        bridge._native_dof_building = None
    if not active:
        return
    if title == "john_wick_le":
        previous = getattr(bridge, "_native_dof_car", None)
        if previous is not None and previous[0] is not host:
            if previous[2] and previous[0].up:
                previous[0].send_state("E", CAR_GEAR, 0)
            previous = None
        ends = car_end_switches(bridge)
        old_ends = previous[1] if previous else None
        was_moving = previous[2] if previous else False
        moving = ends == (False, False) and (
            was_moving or old_ends in ((True, False), (False, True))
        )
        if moving != was_moving:
            host.send_state("E", CAR_GEAR, int(moving))
        bridge._native_dof_car = host, ends, moving
        return
    position = coilmap.stepper(data, 10, 0)
    now = time.monotonic()
    previous = getattr(bridge, "_native_dof_building", None)
    next_pulse = 0
    if previous is not None and previous[0] is host:
        _, old_position, next_pulse = previous
        if old_position is not None and position is not None and position != old_position and now >= next_pulse:
            host.send("E", BUILDING_GEAR, 1)
            host.send("E", BUILDING_GEAR, 0)
            next_pulse = now + 0.30
    bridge._native_dof_building = host, position, next_pulse


def poll(bridge, data, coilmap):
    title = bridge.native_title
    host = bridge.dof
    native = (host is not None and host.up and not bridge._outputs_cleared
              and (host._backend == "native" or host.how.startswith("VPX 10.9 libdof"))
              and not (bridge.b2s is not None and bridge.b2s.up))
    poll_additional_motors(bridge, data, coilmap, title, host, native)
    active = native and title in POLL_TITLES

    if not active or title != "beatles":
        release_record(bridge)
    if not active or title != "rush_le":
        bridge._native_dof_rush = None
    if not active or title != "jaws_le":
        bridge._native_dof_jaws = None
    if not active:
        return

    events = getattr(host, "spike2_events", ())
    if title == "beatles" and "E903" in events:
        poll_record(bridge, host, data)
    elif title == "rush_le" and "E904" in events:
        poll_clock(bridge, host, data, coilmap)
    elif title == "jaws_le" and ("E901" in events or f"E{JAWS_FAN}" in events):
        poll_jaws(bridge, host, data, coilmap, events)


def reset(bridge):
    release_record(bridge)
    for name in ("_native_dof_rush", "_native_dof_jaws", "_native_dof_building", "_native_dof_car"):
        setattr(bridge, name, None)
