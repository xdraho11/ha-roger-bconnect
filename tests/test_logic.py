"""Tests for position planning and event-log diffing (no Home Assistant, no fixtures).

Run: python3 -m unittest discover -s tests -v
"""

import importlib.util
import pathlib
import sys
import unittest

API_PATH = pathlib.Path(__file__).parents[1] / "custom_components" / "roger_bconnect" / "api.py"
_spec = importlib.util.spec_from_file_location("roger_api_logic", API_PATH)
api = importlib.util.module_from_spec(_spec)
sys.modules["roger_api_logic"] = api
_spec.loader.exec_module(api)

C = api.GateCommand
A = api.GateAction


def status(action=5, pos=0, unknown=False):
    return api.GateStatus.from_payload(
        {"actionMot1": action, "posMot1": pos, "unknownPosMot1": unknown, "powerStatus": 0}
    )


def event(seq, type_=6, value=5, status_=4):
    # [i, seq, cmd_bits, safety_bits, status, date_flag, value, type, ss, mm, hh, dd, MM, YY]
    return api.LogEvent.from_row([0, seq, 0, 16, status_, 0, value, type_, 0, 0, 0, 0, 0, 0])


class PositionToRawTests(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(api.position_to_raw(100), 0)
        self.assertEqual(api.position_to_raw(0), 15)
        self.assertEqual(api.position_to_raw(90), 2)   # 1.5 rounds half up
        self.assertEqual(api.position_to_raw(70), 5)   # 4.5 rounds half up
        self.assertEqual(api.position_to_raw(50), 8)
        self.assertEqual(api.position_to_raw(150), 0)
        self.assertEqual(api.position_to_raw(-5), 15)


class PlanMoveTests(unittest.TestCase):
    def test_full_open_runs_to_limit_switch(self):
        plan = api.plan_move(status(action=2, pos=4), 100)
        self.assertEqual(plan.command, C.OPEN)
        self.assertFalse(plan.stop_at_target)

    def test_full_close_runs_to_limit_switch(self):
        plan = api.plan_move(status(action=5, pos=0), 0)
        self.assertEqual(plan.command, C.CLOSE)
        self.assertFalse(plan.stop_at_target)

    def test_already_open_or_closed(self):
        self.assertIsNone(api.plan_move(status(action=5, pos=0), 100))
        self.assertIsNone(api.plan_move(status(action=6, pos=15), 0))

    def test_stopped_at_pos0_but_not_open_still_opens(self):
        self.assertEqual(api.plan_move(status(action=2, pos=0), 100).command, C.OPEN)

    def test_intermediate_close(self):
        plan = api.plan_move(status(action=5, pos=0), 90)
        self.assertEqual((plan.command, plan.target_raw, plan.stop_at_target), (C.CLOSE, 2, True))
        self.assertTrue(plan.closing)
        self.assertFalse(plan.reached(1))
        self.assertTrue(plan.reached(2))
        self.assertTrue(plan.reached(3))

    def test_intermediate_open(self):
        plan = api.plan_move(status(action=2, pos=10), 50)
        self.assertEqual((plan.command, plan.target_raw), (C.OPEN, 8))
        self.assertFalse(plan.reached(9))
        self.assertTrue(plan.reached(8))
        self.assertTrue(plan.moving_as_planned(A.OPENING))
        self.assertFalse(plan.moving_as_planned(A.CLOSING))

    def test_already_at_intermediate_target(self):
        self.assertIsNone(api.plan_move(status(action=2, pos=8), 50))

    def test_unknown_position_raises(self):
        with self.assertRaises(api.RogerCommandError):
            api.plan_move(status(action=7, pos=0, unknown=True), 50)

    def test_unknown_position_full_travel_allowed(self):
        self.assertEqual(api.plan_move(status(action=7, pos=0, unknown=True), 100).command, C.OPEN)


class NewEventsTests(unittest.TestCase):
    def test_first_call_sets_baseline_only(self):
        fresh, last = api.new_events([event(5), event(6)], None)
        self.assertEqual((fresh, last), ([], 6))

    def test_reports_new_oldest_first(self):
        fresh, last = api.new_events([event(9), event(8), event(7), event(6)], 6)
        self.assertEqual([e.seq for e in fresh], [7, 8, 9])
        self.assertEqual(last, 9)

    def test_nothing_new(self):
        self.assertEqual(api.new_events([event(6), event(5)], 6), ([], 6))

    def test_log_reset_resets_baseline(self):
        self.assertEqual(api.new_events([event(2), event(1)], 60), ([], 2))

    def test_empty_log(self):
        self.assertEqual(api.new_events([], 5), ([], 5))


class EventSourceTests(unittest.TestCase):
    def test_sources(self):
        self.assertEqual(event(1, type_=1, value=7).source, "radio")
        self.assertEqual(event(1, type_=2, value=2).source, "bconnect_local")
        self.assertEqual(event(1, type_=3, value=3).source, "bconnect_cloud")
        self.assertEqual(event(1, type_=0, value=4).source, "terminal_board")
        self.assertEqual(event(1, type_=6, value=5).source, "safety")

    def test_is_command_and_dict(self):
        e = event(12, type_=1, value=7, status_=2)
        self.assertTrue(e.is_command)
        d = e.as_dict()
        self.assertEqual(d["text"], "Radio command: RX1")
        self.assertEqual(d["status_text"], "Opening")
        self.assertEqual(d["safety_inputs"], ["FT1"])
        self.assertFalse(event(1, type_=6).is_command)


if __name__ == "__main__":
    unittest.main()
