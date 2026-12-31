"""The cabinet strip plugin, driven by a stand-in for VPX. No player or game is needed."""

import ctypes as c
import time

import pytest

from spike2_vpx import lights_plugin

DLL = lights_plugin.BUNDLE / "plugin-spike2lights64.dll"
needs_dll = pytest.mark.skipif(not DLL.is_file(), reason="Build tools/vpmu first")

CALLBACK = c.CFUNCTYPE(None, c.c_uint, c.c_void_p, c.c_void_p)
GET_STATE = c.CFUNCTYPE(None, c.c_void_p, c.c_void_p)


class Setting(c.Structure):
    # propId, name, description, isUserEditable, type, then a string setting: default, get, set
    _fields_ = [("propId", c.c_char_p), ("name", c.c_char_p), ("description", c.c_char_p),
                ("editable", c.c_int), ("type", c.c_int), ("default", c.c_char_p),
                ("get", c.c_void_p), ("set", c.CFUNCTYPE(None, c.c_char_p))]


class StateDef(c.Structure):
    _fields_ = [("name", c.c_char_p), ("desc", c.c_char_p), ("mappingId", c.c_uint32), ("dataFormat", c.c_int),
                ("semanticType", c.c_int), ("context", c.c_void_p), ("get", GET_STATE), ("set", c.c_void_p)]


class StateSrc(c.Structure):
    _fields_ = [("id", c.c_uint64), ("name", c.c_char_p), ("desc", c.c_char_p), ("nStates", c.c_uint),
                ("states", c.POINTER(StateDef))]


class GetStateSrc(c.Structure):
    _fields_ = [("max", c.c_uint), ("count", c.c_uint), ("entries", c.POINTER(StateSrc))]


class Event(c.Structure):
    _fields_ = [("type", c.c_uint8), ("index", c.c_int32), ("value", c.c_int32)]


class Host:
    """Just enough of VPX's message API for one plugin."""

    def __init__(self, zones, levels, solenoids=()):
        self.zones, self.levels = zones, levels
        self.solenoids = dict(solenoids)
        self.ids, self.subscribers, self.events = {}, {}, []
        self.getters = []
        self.definitions = (StateDef * len(levels))()
        for index, number in enumerate(levels):
            getter = GET_STATE(lambda _, result, number=number: c.memmove(
                result, bytes([self.levels[number]]), 1))
            self.getters.append(getter)
            self.definitions[index] = StateDef(mappingId=number, dataFormat=1, get=getter)
        self.drivers = (StateDef * len(self.solenoids))()
        for index, number in enumerate(self.solenoids):
            getter = GET_STATE(lambda _, result, number=number: c.memmove(
                result, bytes([self.solenoids[number]]), 1))
            self.getters.append(getter)
            self.drivers[index] = StateDef(mappingId=number, dataFormat=1, get=getter)
        signatures = [
            (c.c_uint, c.c_char_p), (None, c.c_uint32, c.c_void_p), (c.c_uint, c.c_char_p, c.c_char_p),
            (None, c.c_uint32, c.c_uint, c.c_void_p, c.c_void_p), (None, c.c_uint, c.c_void_p, c.c_void_p),
            (None, c.c_uint32, c.c_uint, c.c_void_p), (None, c.c_uint32, c.c_uint, c.c_uint32, c.c_void_p),
            (None, c.c_uint), (None, c.c_uint32, c.POINTER(Setting)), (None, c.c_uint32, c.c_void_p),
            (None, c.c_uint32, c.c_double, c.c_void_p, c.c_void_p), (None, c.c_uint32)]
        bodies = [lambda *_: 0, lambda *_: None, self.message, self.subscribe, lambda *_: None, self.broadcast,
                  lambda *_: None, lambda *_: None, self.register, lambda *_: None, lambda *_: None,
                  lambda *_: None]
        self.functions = [c.CFUNCTYPE(*signature)(body) for signature, body in zip(signatures, bodies)]

        class Api(c.Structure):
            _fields_ = [("version", c.c_int)] + [(f"f{i}", c.c_void_p) for i in range(len(signatures))]

        self.api = Api(1, *(c.cast(function, c.c_void_p) for function in self.functions))

    def message(self, namespace, name):
        return self.ids.setdefault((namespace.decode(), name.decode()), len(self.ids) + 1)

    def subscribe(self, _endpoint, message, callback, _data):
        self.subscribers[message] = CALLBACK(callback)

    def register(self, _endpoint, setting):
        setting.contents.set(str(self.zones).encode())

    def broadcast(self, _endpoint, message, data):
        if message == self.ids.get(("Controller", "GetStateSrc:1")):
            query = GetStateSrc.from_address(data)
            if query.max:
                # resId 10 is the VPinMAME lamp group, 8 the solenoid group.
                query.entries[0] = StateSrc(id=10 << 32, nStates=len(self.levels), states=self.definitions)
                query.entries[1] = StateSrc(id=8 << 32, nStates=len(self.solenoids), states=self.drivers)
            query.count = 2
        elif message == self.ids.get(("B2S", "OnStateChange:1")):
            event = Event.from_address(data)
            self.events.append((chr(event.type), event.index, event.value))

    def emit(self, namespace, name):
        message = self.ids[namespace, name]
        self.subscribers[message](message, None, None)

    def frame(self, delay=0.02):
        time.sleep(delay)
        self.events.clear()
        self.emit("VPX", "OnPrepareFrame:1")
        return {index: value for _, index, value in self.events}


def wait_for(host, expected, timeout=1.0):
    seen = {}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        seen.update(host.frame())
        if all(seen.get(index) == value for index, value in expected.items()):
            return seen
    raise AssertionError(f"expected {expected}, last {seen}")


@needs_dll
def test_the_plugin_sends_dof_events_for_lamp_changes(tmp_path):
    zones = tmp_path / "zones é.txt"
    zones.write_text("zone 30000 100 1,2,3\nzone 30008 25 1,2,3 4,5,6\n")
    host = Host(zones, dict.fromkeys(range(1, 7), 0))
    dll = c.CDLL(str(DLL))
    dll.Spike2LightsPluginLoad(1, c.byref(host.api))
    try:
        host.emit("VPX", "OnGameStart:1")
        assert host.frame() == {}  # dark, as DOF starts

        host.levels.update({1: 255, 2: 100})
        wait_for(host, {30001: 255, 30009: 64})  # orange, the speaker zone at a quarter
        assert {kind for kind, _, _ in host.events} == {"E"}
        assert host.frame() == {}

        host.levels.update({1: 100, 2: 0})
        wait_for(host, {30000: 100, 30001: 0, 30008: 25, 30009: 0})  # fine brightness, speaker at 25%

        time.sleep(1.1)
        assert host.frame() == {30000: 100, 30008: 25}  # repeated for a DOF that started late

        host.levels.update({1: 0})
        wait_for(host, {30000: 0, 30008: 0})
    finally:
        dll.Spike2LightsPluginUnload()


@needs_dll
def test_attack_and_release_envelopes(tmp_path):
    dll = c.CDLL(str(DLL))
    smooth = dll.Spike2LightsSmooth
    smooth.restype = c.c_double
    smooth.argtypes = [c.c_double, c.c_int, c.c_double]
    assert smooth(0.0, 255, 0.015) == pytest.approx(127.5)
    assert smooth(0.0, 255, 0.030) == pytest.approx(255.0)
    assert smooth(255.0, 0, 0.125) == pytest.approx(127.5)
    assert smooth(255.0, 0, 0.250) == pytest.approx(0.0)
    assert smooth(255.0, 100, 10.0) == pytest.approx(100.0)
    assert smooth(0.0, 10, 10.0) == pytest.approx(10.0)
    assert smooth(40.0, 0, -1.0) == pytest.approx(40.0)

    zones = tmp_path / "zones.txt"
    zones.write_text("zone 30000 100 1,2,3\n")
    host = Host(zones, {1: 0, 2: 0, 3: 0})
    dll.Spike2LightsPluginLoad(1, c.byref(host.api))
    try:
        host.emit("VPX", "OnGameStart:1")
        assert host.frame() == {}
        host.levels.update({1: 255})
        wait_for(host, {30000: 255})
        host.levels.update({1: 0})
        first = host.frame(0.016)
        assert 0 < first.get(30000, 0) < 255  # the old colour fades out instead of snapping dark
        wait_for(host, {30000: 0})
    finally:
        dll.Spike2LightsPluginUnload()

@needs_dll
def test_colour_hysteresis_and_short_fade(tmp_path):
    dll = c.CDLL(str(DLL))
    fade = dll.Spike2LightsColourFade
    fade.restype = c.c_double
    fade.argtypes = [c.c_double, c.c_double]
    assert fade(255.0, 0.025) == pytest.approx(127.5)
    assert fade(255.0, 0.050) == pytest.approx(0.0)
    assert fade(100.0, 10.0) == pytest.approx(0.0)
    assert fade(40.0, -1.0) == pytest.approx(40.0)

    zones = tmp_path / "zones.txt"
    zones.write_text("zone 30000 100 1,2,3\n")
    host = Host(zones, {1: 0, 2: 0, 3: 0})
    dll.Spike2LightsPluginLoad(1, c.byref(host.api))
    try:
        host.emit("VPX", "OnGameStart:1")
        assert host.frame() == {}
        host.levels.update({1: 255})
        wait_for(host, {30000: 255})  # red

        # A hue that does not hold keeps the old colour and does not flicker.
        host.levels.update({1: 0, 3: 255})
        assert host.frame(0.016) == {}
        host.levels.update({1: 255, 3: 0})
        assert host.frame(0.016) == {}

        host.levels.update({1: 0, 3: 255})  # blue now persists
        events = []
        deadline = time.monotonic() + 1.5
        seen = {}
        while time.monotonic() < deadline:
            frame = host.frame(0.016)
            seen.update(frame)
            events.extend(frame.items())
            if seen.get(30000) == 0 and seen.get(30005) == 255:
                break
        else:
            raise AssertionError(f"colour change did not settle: {seen}")

        assert any(index == 30000 and 0 < value < 255 for index, value in events)
        last_red = max(position for position, (index, _) in enumerate(events) if index == 30000)
        first_blue = min(position for position, (index, _) in enumerate(events) if index == 30005)
        assert last_red < first_blue  # fade the old hue out before lighting the new one
    finally:
        dll.Spike2LightsPluginUnload()



@needs_dll
def test_solenoid_lights_and_tables_that_only_switch_them(tmp_path):
    zones = tmp_path / "zones.txt"
    zones.write_text("zone 30000 100 s32,s31,s30\nzone 30008 100 32,31,30\nswitched\n")
    host = Host(zones, dict.fromkeys((30, 31, 32), 0), dict.fromkeys((30, 31, 32), 0))
    dll = c.CDLL(str(DLL))
    dll.Spike2LightsPluginLoad(1, c.byref(host.api))
    try:
        host.emit("VPX", "OnGameStart:1")
        host.solenoids.update({32: 1})  # on or off only: on is full brightness
        wait_for(host, {30000: 255})  # red, and the lamps of the same numbers stay apart

        host.solenoids.update({32: 0, 30: 128})  # a level: from now on 1 is nearly dark
        wait_for(host, {30000: 0, 30005: 128})
        host.solenoids.update({30: 0, 31: 1})
        wait_for(host, {30005: 0, 30003: 1})
    finally:
        dll.Spike2LightsPluginUnload()


@needs_dll
@pytest.mark.parametrize("pixels, expected", [
    ([(0, 0, 0)], (-1, 0)),
    ([(255, 0, 0)], (0, 255)),
    ([(255, 30, 10)], (0, 255)),
    ([(255, 128, 0)], (1, 255)),
    ([(255, 230, 0)], (2, 255)),
    ([(0, 255, 0)], (3, 255)),
    ([(0, 200, 190)], (4, 200)),
    ([(0, 0, 40)], (5, 40)),
    ([(200, 0, 255)], (6, 255)),
    ([(90, 80, 70)], (7, 90)),
    ([(3, 0, 0)], (0, 3)),
    ([(255, 0, 0), (0, 0, 255)], (6, 255)),
])
def test_colors_and_brightness(pixels, expected):
    dll = c.CDLL(str(DLL))
    levels = (c.c_uint8 * (3 * len(pixels)))(*(level for pixel in pixels for level in pixel))
    colour, value = c.c_int(), c.c_int()
    dll.Spike2LightsZoneColour(levels, len(pixels), 100, c.byref(colour), c.byref(value))
    assert (colour.value, value.value) == expected


def test_install_copies_only_a_complete_plugin_and_remove_leaves_other_files(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    monkeypatch.setattr(lights_plugin, "BUNDLE", bundle)
    assert not lights_plugin.install(tmp_path / "prefs")
    for name in lights_plugin.FILES:
        (bundle / name).write_text(name)
    assert lights_plugin.install(tmp_path / "prefs") and lights_plugin.install(tmp_path / "prefs")
    target = lights_plugin.folder(tmp_path / "prefs")
    assert sorted(p.name for p in target.iterdir()) == sorted(lights_plugin.FILES)
    (target / "notes.txt").touch()
    lights_plugin.remove(target)
    assert [p.name for p in target.iterdir()] == ["notes.txt"]
