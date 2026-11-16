"""Offline tests only: no robot commands."""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import run_health as rh
from experiment_sequence import ExperimentSequenceController, SequenceValidationError

PLAN = {
    "agent_ids": [12, 14],
    "trial_duration_ms": 60000,
    "inter_trial_pause_ms": 20000,
    "first_start_delay_ms": 20000,
    "phase_differences_rad": [1.0] * 10,
}


def write_sessions(root: Path, agent_id: int, volts: list[float]) -> None:
    for i, v in enumerate(volts):
        d = root / f"20261101_1200{i:02d}"
        d.mkdir(parents=True, exist_ok=True)
        meta = {"agents": {str(agent_id): {"status_last": {"volt": v}}}}
        (d / "session_meta.json").write_text(json.dumps(meta))


class MissingStartTests(unittest.TestCase):
    def test_schedule_matches_observed_starts(self):
        # ps261116_025833: ID14 START trial1 02:59:13, trial2 03:00:33 (80 s period)
        starts = rh.expected_trial_starts(1000.0, PLAN)
        self.assertEqual(starts[:2], [1000.0, 1080.0])
        self.assertEqual(rh.trial_index_at(1030.0, starts, 60.0), 1)
        self.assertIsNone(rh.trial_index_at(1065.0, starts, 60.0))

    def test_replay_id12_no_start(self):
        starts = rh.expected_trial_starts(1000.0, PLAN)
        events = [{"agent_id": 14, "event": "START", "trial": 1}]
        started = rh.started_trials_by_agent(events)
        self.assertEqual(
            rh.find_missing_starts(agent_ids=[12, 14], starts=starts, now=1005.0,
                                   started=started, running_seen={}, already_reported=set()),
            [],
        )  # inside grace period
        alerts = rh.find_missing_starts(agent_ids=[12, 14], starts=starts, now=1010.0,
                                        started=started, running_seen={}, already_reported=set())
        self.assertEqual([(a["trial"], a["agent_id"]) for a in alerts], [(1, 12)])
        self.assertIn("相手機[14]は開始済み", alerts[0]["message"])

    def test_status_paused0_counts_as_running(self):
        starts = rh.expected_trial_starts(1000.0, PLAN)
        alerts = rh.find_missing_starts(agent_ids=[12, 14], starts=starts, now=1010.0,
                                        started={14: {1}}, running_seen={12: {1}},
                                        already_reported=set())
        self.assertEqual(alerts, [])

    def test_reported_once(self):
        starts = rh.expected_trial_starts(1000.0, PLAN)
        alerts = rh.find_missing_starts(agent_ids=[12, 14], starts=starts, now=1010.0,
                                        started={14: {1}}, running_seen={},
                                        already_reported={(1, 12)})
        self.assertEqual(alerts, [])


class VoltageTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def test_per_agent_baseline(self):
        write_sessions(self.root, 12, [5.56] * 6)
        limits = rh.voltage_threshold(self.root, 12)
        self.assertAlmostEqual(limits["threshold_v"], 5.26)

    def test_few_samples_use_floor(self):
        write_sessions(self.root, 14, [4.78, 4.76])
        self.assertEqual(rh.voltage_threshold(self.root, 14)["threshold_v"], rh.VOLTAGE_FLOOR_V)

    def test_start_check(self):
        write_sessions(self.root, 12, [5.56] * 6)
        observed = [{"id": 12, "volt": 5.0}, {"id": 14, "volt": 4.79}]
        summary, problems = rh.check_start_voltage(observed, [12, 14], self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("ID 12", problems[0])
        self.assertEqual(summary["14"]["start_v"], 4.79)
        _, problems = rh.check_start_voltage([{"id": 12, "volt": -1.0}], [12], self.root)
        self.assertIn("取得できません", problems[0])

    def test_voltage_log_only_fresh_new_samples(self):
        log = rh.VoltageLog(self.root / "v.csv")
        now = 100.0
        obs = [{"id": 12, "volt": 5.5, "paused": 0, "last_seen": 99.5},
               {"id": 14, "volt": 4.8, "paused": 0, "last_seen": 90.0}]  # stale
        self.assertEqual(len(log.append(obs, 1, now)), 1)
        self.assertEqual(len(log.append(obs, 1, now + 1)), 0)  # same STATUS
        self.assertEqual((self.root / "v.csv").read_text().count("\n"), 2)


class ControllerHealthTickTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.now = 2000.0
        self.observed = []
        self.ctrl = ExperimentSequenceController(
            self.root / "seq.yaml", self.root, None, lambda ids: self.observed
        )
        self.ctrl._plan = dict(PLAN)
        self.ctrl._voltage_log = rh.VoltageLog(self.root / "voltage_log.csv")
        self.ctrl._state = {
            "status": "running_autonomous",
            "start_at_epoch": 1000.0,
            "event_log": [{"agent_id": 14, "event": "START", "trial": 1}],
            "health_alerts": [],
            "voltage": {"12": {"threshold_v": 5.26, "min_v": 5.6}, "14": {"threshold_v": 4.4, "min_v": 4.79}},
        }

    def test_tick_flags_missing_start_and_low_voltage(self):
        self.observed = [
            {"id": 12, "volt": 5.61, "paused": 1, "last_seen": 1009.5},
            {"id": 14, "volt": 4.2, "paused": 0, "last_seen": 1009.5},
        ]
        with patch("log_receiver.fm_event") as fm:
            self.ctrl._health_tick(1010.0)
            self.ctrl._health_tick(1011.0)
        kinds = [(a["kind"], a["agent_id"]) for a in self.ctrl._state["health_alerts"]]
        self.assertEqual(sorted(kinds), [("low_voltage", 14), ("missing_start", 12)])
        self.assertEqual(fm.call_count, 2)
        self.assertEqual(self.ctrl._state["voltage"]["14"]["min_v"], 4.2)

    def test_start_rejects_low_voltage(self):
        write_sessions(self.root, 12, [5.56] * 6)
        self.ctrl._state = {"status": "idle"}
        self.observed = [{"id": 12, "volt": 5.0}, {"id": 14, "volt": 4.8}]
        with patch.object(self.ctrl, "_load_plan", return_value=dict(PLAN)), \
             patch.object(self.ctrl, "_validate_targets", return_value=[]):
            with self.assertRaisesRegex(SequenceValidationError, "ID 12: 電圧"):
                asyncio.run(self.ctrl.start())


if __name__ == "__main__":
    unittest.main()
