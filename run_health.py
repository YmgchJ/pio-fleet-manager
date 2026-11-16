"""Run-health checks for autonomous sequences (no robot commands).

1. Missing trial START: each trial's expected start time is derived from the
   planned schedule.  When a robot has neither sent START for that trial nor
   reported paused=0 in STATUS after the grace period, it is flagged.
   Underwater Wi-Fi can drop events, so this is a warning for visual check,
   not proof that the robot stopped.
2. Voltage: the STATUS ``volt`` value (INA226 bus voltage) is compared with a
   per-robot baseline from past sessions.  Robots differ (e.g. ID12 ~5.6 V,
   ID13/14 ~4.8 V), so a single absolute threshold is only a floor.
"""
from __future__ import annotations

import csv
import json
import statistics
import time
from pathlib import Path
from typing import Any, Iterable

START_GRACE_S = 8.0
STATUS_FRESH_S = 3.0
VOLTAGE_FLOOR_V = 4.4
VOLTAGE_DROP_V = 0.3
BASELINE_MIN_SAMPLES = 5
BASELINE_MAX_SESSIONS = 30


def expected_trial_starts(start_at_epoch: float, plan: dict[str, Any]) -> list[float]:
    """PC epoch of each trial's planned motion start.

    ``start_at_epoch`` already includes first_start_delay + one pause, which
    matches the observed first START (e.g. GO 02:58:34 -> START 02:59:13).
    """
    period_s = (plan["trial_duration_ms"] + plan["inter_trial_pause_ms"]) / 1000.0
    total = len(plan["phase_differences_rad"])
    return [float(start_at_epoch) + k * period_s for k in range(total)]


def trial_index_at(now: float, starts: list[float], trial_duration_s: float) -> int | None:
    """1-based trial running at ``now`` (None during pauses/outside)."""
    for k, t0 in enumerate(starts, start=1):
        if t0 <= now < t0 + trial_duration_s:
            return k
    return None


def started_trials_by_agent(event_log: Iterable[dict[str, Any]]) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {}
    for entry in event_log:
        if str(entry.get("event", "")) not in ("START", "FEEDBACK_ON", "STOP"):
            continue
        try:
            aid = int(entry.get("agent_id", entry.get("agent")))
            trial = int(entry.get("trial"))
        except (TypeError, ValueError):
            continue
        out.setdefault(aid, set()).add(trial)
    return out


def find_missing_starts(
    *,
    agent_ids: list[int],
    starts: list[float],
    now: float,
    started: dict[int, set[int]],
    running_seen: dict[int, set[int]],
    already_reported: set[tuple[int, int]],
    grace_s: float = START_GRACE_S,
) -> list[dict[str, Any]]:
    """New (trial, agent) pairs past the grace period with no evidence of motion."""
    alerts: list[dict[str, Any]] = []
    for trial, t0 in enumerate(starts, start=1):
        if now < t0 + grace_s:
            break
        others_started = [a for a in agent_ids if trial in started.get(a, set())]
        for aid in agent_ids:
            key = (trial, aid)
            if key in already_reported:
                continue
            if trial in started.get(aid, set()) or trial in running_seen.get(aid, set()):
                continue
            partner_note = (
                f"相手機{others_started}は開始済み" if others_started else "両機とも開始通知なし（通信断の可能性）"
            )
            alerts.append(
                {
                    "kind": "missing_start",
                    "trial": trial,
                    "agent_id": aid,
                    "expected_epoch": t0,
                    "detected_epoch": now,
                    "message": (
                        f"ID {aid}: 試行{trial}の開始通知なし（予定から{now - t0:.0f} s経過，"
                        f"STATUSでも動作中を確認できず）｜{partner_note}｜目視で確認してください"
                    ),
                }
            )
    return alerts


def _session_volts(experiments_dir: Path, agent_id: int) -> list[float]:
    values: list[float] = []
    metas = sorted(Path(experiments_dir).glob("2*/session_meta.json"))
    for path in reversed(metas):
        if len(values) >= BASELINE_MAX_SESSIONS:
            break
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        bucket = (meta.get("agents") or {}).get(str(agent_id)) or {}
        for key in ("status_recording", "status_last"):
            volt = (bucket.get(key) or {}).get("volt")
            try:
                volt = float(volt)
            except (TypeError, ValueError):
                continue
            if volt > 0:
                values.append(volt)
                break
    return values


def voltage_threshold(
    experiments_dir: Path,
    agent_id: int,
    floor_v: float = VOLTAGE_FLOOR_V,
    drop_v: float = VOLTAGE_DROP_V,
) -> dict[str, Any]:
    history = _session_volts(experiments_dir, agent_id)
    baseline = statistics.median(history) if len(history) >= BASELINE_MIN_SAMPLES else None
    threshold = max(floor_v, baseline - drop_v) if baseline is not None else floor_v
    return {
        "baseline_v": baseline,
        "baseline_sessions": len(history),
        "threshold_v": round(threshold, 3),
        "rule": (
            f"max({floor_v} V, 過去{len(history)}セッション中央値 {baseline:.2f} V − {drop_v} V)"
            if baseline is not None
            else f"下限 {floor_v} V（過去記録{len(history)}件のため基準値なし）"
        ),
    }


def check_start_voltage(
    observed: list[dict[str, Any]],
    agent_ids: list[int],
    experiments_dir: Path,
    floor_v: float = VOLTAGE_FLOOR_V,
    drop_v: float = VOLTAGE_DROP_V,
) -> tuple[dict[str, Any], list[str]]:
    """Return per-agent voltage summary and blocking problems."""
    by_id = {int(item.get("id")): item for item in observed}
    summary: dict[str, Any] = {}
    problems: list[str] = []
    for aid in agent_ids:
        limits = voltage_threshold(experiments_dir, aid, floor_v, drop_v)
        item = by_id.get(aid)
        volt = None if item is None else item.get("volt")
        try:
            volt = None if volt is None else float(volt)
        except (TypeError, ValueError):
            volt = None
        summary[str(aid)] = {"start_v": volt, "min_v": volt, **limits}
        if item is None:
            continue  # online check is reported by target validation
        if volt is None or volt < 0:
            problems.append(f"ID {aid}: 電圧を取得できません（INA226未検出の可能性）")
        elif volt < limits["threshold_v"]:
            problems.append(
                f"ID {aid}: 電圧 {volt:.2f} V < 閾値 {limits['threshold_v']:.2f} V"
                f"（{limits['rule']}）。電池を交換・充電してください"
            )
    return summary, problems


class VoltageLog:
    """Append-only CSV of STATUS voltage samples during a sequence."""

    FIELDS = ("pc_epoch", "agent_id", "volt", "paused", "status_age_s", "trial")

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._last_seen: dict[int, float] = {}

    def append(self, observed: list[dict[str, Any]], trial: int | None, now: float | None = None) -> list[dict[str, Any]]:
        now = time.time() if now is None else now
        rows = []
        for item in observed:
            try:
                aid = int(item.get("id"))
                last_seen = float(item.get("last_seen"))
            except (TypeError, ValueError):
                continue
            if self._last_seen.get(aid) == last_seen or now - last_seen > STATUS_FRESH_S:
                continue  # only new, fresh STATUS samples
            self._last_seen[aid] = last_seen
            rows.append(
                {
                    "pc_epoch": f"{now:.3f}",
                    "agent_id": aid,
                    "volt": item.get("volt"),
                    "paused": item.get("paused"),
                    "status_age_s": f"{now - last_seen:.2f}",
                    "trial": "" if trial is None else trial,
                }
            )
        if rows:
            new_file = not self.path.exists()
            with open(self.path, "a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=self.FIELDS)
                if new_file:
                    writer.writeheader()
                writer.writerows(rows)
        return rows
