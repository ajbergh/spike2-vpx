import contextlib
import csv
import io
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "spike2_emu"))
import coilmap  # noqa: E402
import coilspy  # noqa: E402
import padsw  # noqa: E402


def led(counter=0, short_fires=0, deadline=0, power=0, rule_input=None, drive_node=8):
    data = bytearray(coilmap.RULE_READ)
    struct.pack_into("<II", data, 0, coilmap.PADLED_MAGIC, 7)
    coil = 8 * coilmap.COIL_N
    data[coilmap.COIL_OFF + coil] = counter
    drive_coil = drive_node * coilmap.COIL_N
    data[coilmap.DRIVE_PULSE_PWR_OFF + drive_coil] = power
    struct.pack_into("<I", data, coilmap.DRIVE_UNTIL_OFF + 4 * drive_coil, deadline)
    struct.pack_into("<I", data, coilmap.DRIVE_FIRES_OFF + 8, short_fires)
    if rule_input is not None:
        data[coilmap.RULE_PWR_OFF + coil] = 123
        data[coilmap.RULE_IN_OFF + coil] = 0x40 | rule_input
    return bytes(data)


def switches(*active):
    data = bytearray(padsw.OFF_MRG + padsw.MAX_ID)
    struct.pack_into("<I", data, padsw.OFF_MAGIC, padsw.MAGIC)
    for sid in active:
        data[padsw.OFF_MRG + sid] = 1
    return bytes(data)


class SampleBlock:
    def __init__(self, samples):
        self.samples = iter(samples)
        self.generation = 0

    def read(self):
        try:
            self.generation, data = next(self.samples)
        except StopIteration:
            raise KeyboardInterrupt from None
        return data

    def close(self):
        pass


class CaptureCSV(io.StringIO):
    def close(self):
        self.contents = self.getvalue()
        super().close()


class CoilspyTests(unittest.TestCase):
    def run_monitor(self, led_samples, switch_samples, *args):
        blocks = [SampleBlock(led_samples), SampleBlock(switch_samples)]
        tables = (
            {(8, 0): "KICKER", (1, 2): "SHAKER MOTOR"},
            (1, 2),
            {1: {"name": "OLD SWITCH", "node": 8, "bit": 1},
             2: {"name": "NEW SWITCH", "node": 8, "bit": 2},
             3: {"name": "ANOTHER SWITCH", "node": 8, "bit": 3}},
            "device_xy.txt",
        )
        output = io.StringIO()
        csv_file = CaptureCSV()
        with (
            patch.object(sys, "argv", ["coilspy.py", "--csv", "events.csv", *args]),
            patch.object(coilspy, "find_dump", return_value="."),
            patch.object(coilspy.os.path, "exists", side_effect=lambda path: path != "events.csv"),
            patch.object(coilspy, "find_title", return_value="fixture"),
            patch.object(coilspy, "load_tables", return_value=tables),
            patch.object(coilspy, "Block", side_effect=blocks),
            patch.object(coilspy, "open", return_value=csv_file, create=True),
            patch.object(coilspy.signal, "signal"),
            patch.object(coilspy.time, "sleep"),
            contextlib.redirect_stdout(output),
        ):
            coilspy.main()
        return output.getvalue(), list(csv.DictReader(io.StringIO(csv_file.contents)))

    def test_same_poll_closures_have_unknown_order_in_console_and_csv(self):
        output, rows = self.run_monitor(
            [(1, led()), (1, led()), (1, led(counter=1)), (1, led(counter=2))],
            [(1, switches()), (1, switches(1)), (1, switches(2, 3)), (1, switches(2, 3))],
            "--no-switches",
        )
        self.assertEqual([row["kind"] for row in rows], ["COIL", "COIL"])
        detail = "same poll as 2 NEW SWITCH, 3 ANOTHER SWITCH (order unknown)"
        self.assertIn(detail, output)
        self.assertIn(detail, rows[0]["detail"])
        self.assertEqual(rows[0]["after_switch"], "")
        self.assertEqual(rows[0]["after_ms"], "")
        self.assertEqual(rows[1]["after_switch"], "2 NEW SWITCH, 3 ANOTHER SWITCH")
        self.assertGreaterEqual(int(rows[1]["after_ms"]), 0)
        self.assertNotIn("OLD SWITCH", output)

    def test_replacement_baselines_both_blocks_and_preserves_normal_counter_wrap(self):
        _, rows = self.run_monitor(
            [(1, led(counter=5, short_fires=4)), (1, led(counter=5, short_fires=4)),
             (2, led(counter=254)), (2, led(counter=255)), (2, led(counter=0))],
            [(1, switches()), (1, switches(1)), (2, switches()), (2, switches()), (2, switches())],
        )
        self.assertEqual([row["kind"] for row in rows], ["SW on", "COIL", "COIL"])
        self.assertTrue(all(not row["after_switch"] for row in rows))
        self.assertTrue(all(row["detail"] == "fire counter advanced" for row in rows[1:]))

    def test_unidentified_short_fires_respect_coil_filters(self):
        led_samples = [(1, led()), (1, led(short_fires=1))]
        switch_samples = [(1, switches()), (1, switches())]
        _, rows = self.run_monitor(led_samples, switch_samples)
        self.assertEqual([row["kind"] for row in rows], ["COIL ?"])
        self.assertIn("address unknown", rows[0]["what"])
        for args in (("--shaker",), ("--coil", "KICKER")):
            with self.subTest(args=args):
                _, rows = self.run_monitor(led_samples, switch_samples, *args)
                self.assertEqual(rows, [])

    def test_cleared_drive_does_not_claim_a_specific_command(self):
        _, rows = self.run_monitor(
            [(1, led(counter=2, deadline=25, power=50)), (1, led(counter=3))],
            [(1, switches()), (1, switches())],
        )
        self.assertEqual([row["kind"] for row in rows], ["COIL off"])
        self.assertEqual(rows[0]["detail"], "drive cleared (off or zero-power command)")

    def test_counter_and_later_drive_update_report_one_fire(self):
        _, rows = self.run_monitor(
            [(1, led()), (1, led(counter=1)), (1, led(counter=1, deadline=30, power=50)),
             (1, led(counter=2, deadline=45, power=70))],
            [(1, switches())] * 4,
        )
        self.assertEqual([row["kind"] for row in rows], ["COIL", "COIL"])
        self.assertEqual(rows[0]["detail"], "fire counter advanced")
        self.assertIn("pulse 70/255", rows[1]["detail"])

    def test_drive_update_reports_fire_on_nodes_without_counters(self):
        _, rows = self.run_monitor(
            [(1, led()), (1, led(deadline=30, power=50, drive_node=1))], [(1, switches())] * 2,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id_or_node"], "1")
        self.assertIn("pulse 50/255", rows[0]["detail"])

    def test_new_rule_uses_its_own_switch_when_multiple_switches_close(self):
        _, rows = self.run_monitor(
            [(1, led(rule_input=1)), (1, led(rule_input=2))],
            [(1, switches()), (1, switches(1, 2))],
        )
        inferences = [row for row in rows if row["kind"] == "COIL rule"]
        self.assertEqual(len(inferences), 1)
        self.assertEqual(inferences[0]["detail"], "inferred from switch 2 NEW SWITCH")


if __name__ == "__main__":
    unittest.main()
