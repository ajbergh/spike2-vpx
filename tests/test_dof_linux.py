"""DOF on Linux: the plugin's DOF requests through the sidecar, libdof.so's
discovery, and (where a VPX 10.9 Linux build is at hand) the real libdof.so
driving a NullOutputController, so no cabinet hardware is needed."""

import glob
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
import padcontroller  # noqa: E402
import padsidecar  # noqa: E402

LINUX = sys.platform.startswith("linux")


def find_libdof():
    """PAD_TEST_LIBDOF, else a VPX 10.9 Linux build's under ~/VPX."""
    given = os.environ.get("PAD_TEST_LIBDOF")
    if given:
        return given if os.path.isfile(given) else None
    found = sorted(glob.glob(os.path.expanduser("~/VPX/VPinballX*/plugins/dof/libdof.so")))
    return found[-1] if found else None


def write_null_cabinet(base, rom="godzilla_le", event=200):
    """<base>/directoutputconfig with one NullOutputController output that
    the ROM's E<event> drives."""
    cfg = Path(base) / "directoutputconfig"
    cfg.mkdir(parents=True)
    (cfg / "Cabinet.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<Cabinet xmlns="urn:dof">\n'
        "  <Name>Virtual cabinet</Name>\n"
        "  <OutputControllers><NullOutputController><Name>Virtual Null</Name></NullOutputController>"
        "</OutputControllers>\n  <Toys>\n"
        "    <LedWizEquivalent><Name>LWE 30</Name><LedWizNumber>30</LedWizNumber><Outputs>\n"
        "      <LedWizEquivalentOutput><OutputName>NullOutputController.01</OutputName>"
        "<LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>\n"
        "    </Outputs></LedWizEquivalent>\n  </Toys>\n</Cabinet>\n", encoding="utf-8")
    (cfg / "GlobalConfig_B2SServer.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<GlobalConfig>\n'
        f"  <IniFilesPath>{cfg}</IniFilesPath>\n"
        f"  <CabinetConfigFilePattern>{cfg / 'Cabinet.xml'}</CabinetConfigFilePattern>\n"
        "</GlobalConfig>\n", encoding="utf-8")
    (cfg / "directoutputconfig30.ini").write_text(
        f"[Colors DOF]\nRed=#FF0000\n\n[Config DOF]\n{rom},E{event}\n", encoding="utf-8")
    return cfg


class FakeDof:
    up = True


class FakeBridge:
    def __init__(self):
        self.calls = []
        self.dof = None

    def dof_init(self, rom, table, native_run=""):
        self.calls.append(("dof_init", rom, table, native_run))
        self.dof = FakeDof()
        return True

    def shadow_dof_init(self, native_run="", *, legacy_player=False, rom=""):
        self.calls.append(("shadow_dof_init", native_run, legacy_player, rom))
        return False

    def dof_send(self, kind, number, value):
        self.calls.append(("dof_send", kind, number, value))

    def b2s_dof(self, number, value):
        self.calls.append(("b2s_dof", number, value))

    def dof_finish(self):
        self.calls.append(("dof_finish",))
        self.dof = None
        return True


def talk(bridge, *lines):
    out, log = io.StringIO(), []
    padsidecar.serve(io.StringIO("".join(l + "\n" for l in lines)), out, bridge, log.append)
    return out.getvalue().splitlines(), log


class SidecarDofTest(unittest.TestCase):
    def test_dof_requests_reach_the_bridge(self):
        b = FakeBridge()
        replies, log = talk(
            b, "manageddof",
            "dofinit\tgodzilla_le\t/home/me/VPX tables/Godzilla (PAD).vpx\t",
            "manageddof", "dof E 200 1", "dof S 12 0", "b2sdof 47 1",
            "shadowdofinit\t\t1\tdeadpool", "doffinish", "manageddof")
        self.assertEqual(replies, ["0", "1", "1", "0", "0"])
        self.assertEqual(log, [])
        self.assertEqual(b.calls, [
            ("dof_init", "godzilla_le", "/home/me/VPX tables/Godzilla (PAD).vpx", ""),
            ("dof_send", "E", 200, 1), ("dof_send", "S", 12, 0), ("b2s_dof", 47, 1),
            ("shadow_dof_init", "", True, "deadpool"), ("dof_finish",)])

    def test_a_failing_dof_start_still_answers(self):
        b = FakeBridge()
        b.dof_init = mock.Mock(side_effect=RuntimeError("no libdof"))
        replies, log = talk(b, "dofinit\tafm\t\t", "dof E x 1", "manageddof")
        self.assertEqual(replies, ["0", "0"])
        self.assertEqual(len(log), 2)


class LinuxEnvTest(unittest.TestCase):
    def setUp(self):
        # Linux has no %APPDATA%; where one is set, the Windows layout wins
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("APPDATA", None)


@unittest.skipUnless(LINUX, "libdof.so discovery is Linux's")
class LibdofDiscoveryTest(LinuxEnvTest):
    def test_libdof_so_in_the_vpx_the_plugin_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            so = Path(tmp) / "VPX" / "plugins" / "dof" / "libdof.so"
            so.parent.mkdir(parents=True)
            so.write_bytes(b"\x7fELF")
            data = Path(tmp) / "data"
            with mock.patch.dict(os.environ, {"PAD_VPX_DIR": str(so.parents[2]),
                                              "PAD_VPX_PREF": str(Path(tmp) / "pref")}), \
                    mock.patch.object(padcontroller.padlaunch, "DATA_ROOT", str(data)), \
                    mock.patch.object(padcontroller.padlaunch, "KIT", str(data / "vpx.json")):
                self.assertEqual(padcontroller.libdof_dll_candidates()[0], str(so))
                self.assertEqual(padcontroller._vpx_10_9_pref_dir(), str(Path(tmp) / "pref"))

    def test_the_pref_dir_defaults_to_vpx_s_own(self):
        env = {k: v for k, v in os.environ.items() if k not in ("PAD_VPX_PREF", "XDG_DATA_HOME", "APPDATA")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(padcontroller._vpx_10_9_pref_dir(),
                             os.path.expanduser("~/.local/share/VPinballX/10.9"))


@unittest.skipUnless(LINUX and find_libdof(), "no VPX 10.9 Linux libdof.so (set PAD_TEST_LIBDOF)")
class RealLibdofTest(LinuxEnvTest):
    """The real libdof.so, a virtual cabinet: what a cabinet's hardware
    would get, short of the device itself."""

    def test_the_table_s_event_reaches_a_null_output(self):
        libdof = find_libdof()
        with tempfile.TemporaryDirectory() as tmp:
            write_null_cabinet(tmp)
            log_path = Path(tmp) / "libdof.log"
            with mock.patch.dict(os.environ, {"PAD_LIBDOF_LOG": str(log_path)}):
                dof = padcontroller._LibDofProcess(libdof, tmp)
                try:
                    dof.Init("B2SServer", str(Path(tmp) / "Godzilla (PAD).vpx"), "godzilla_le")
                    dof.UpdateTableElement("E", 200, 1)
                    dof.UpdateTableElement("E", 200, 0)
                finally:
                    dof.Finish()
            text = log_path.read_text(encoding="utf-8")
            self.assertIn("Loaded output controller: NullOutputController", text)
            self.assertIn("Config for RomName godzilla_le exists in LedControl data", text)
            self.assertIn("LedWizEquivalent 30: Resolved 1 of 1 outputs", text)
            self.assertIn("Finishing output controllers", text)

    def test_the_bridge_hosts_it_for_the_plugin(self):
        libdof = find_libdof()
        with tempfile.TemporaryDirectory() as tmp:
            pref = Path(tmp) / "pref"
            write_null_cabinet(pref)
            data = Path(tmp) / "data"
            env = {"PAD_VPX_DIR": str(Path(libdof).parents[2]), "PAD_VPX_PREF": str(pref)}
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(padcontroller.padlaunch, "DATA_ROOT", str(data)), \
                    mock.patch.object(padcontroller.padlaunch, "KIT", str(data / "vpx.json")), \
                    mock.patch.object(padcontroller, "log") as log:
                bridge = padcontroller.Bridge()
                replies, errors = talk(bridge, "dofinit\tgodzilla_le\t\t", "manageddof",
                                       "dof E 200 1", "dof E 200 0")
                host = bridge.dof
                self.assertEqual((replies, errors), (["1", "1"], []))
                self.assertIn("libdof.so", host.how)
                self.assertIn("base %s" % pref, host.how)
                talk(bridge, "doffinish")
                deadline = time.monotonic() + 10
                while host.sent < 2 and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertEqual(host.sent, 2)
                self.assertIsNone(bridge.dof)


if __name__ == "__main__":
    unittest.main()
