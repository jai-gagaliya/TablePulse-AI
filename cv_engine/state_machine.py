"""Per-table temporal confirmation state machine to eliminate false positives and flicker."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, Optional, Sequence


class ConfirmationPhase(str, Enum):
    VACANT = "VACANT"
    CONFIRMING_OCCUPIED = "CONFIRMING_OCCUPIED"
    OCCUPIED = "OCCUPIED"
    CONFIRMING_VACANT = "CONFIRMING_VACANT"


@dataclass
class TableTemporalState:
    table_id: str
    phase: ConfirmationPhase = ConfirmationPhase.VACANT
    occupied: bool = False
    people_count: int = 0
    candidate_since: float | None = None
    last_seen_occupied_ts: float | None = None
    last_seen_empty_ts: float | None = None


@dataclass
class TableEvaluation:
    table_id: str
    occupied: bool
    people_count: int
    confidence: float
    phase: ConfirmationPhase
    changed: bool
    reason: str


class TemporalOccupancyTracker:
    """
    Debounces frame-by-frame person detections using configurable confirmation windows:
    - occupy_confirm_seconds: continuous occupancy required before marking OCCUPIED
      (filters out passing waiters / brief glances).
    - grace_period_seconds: brief missing frames during CONFIRMING_OCCUPIED do not reset progress.
    - vacate_confirm_seconds: continuous emptiness required before marking VACANT
      (protects against temporary seat departures or brief occlusion).
    """

    def __init__(
        self,
        occupy_confirm_seconds: float = 5.0,
        vacate_confirm_seconds: float = 12.0,
        grace_period_seconds: float = 6.0,
        confirm_grace_seconds: float | None = None,
        seated_fast_confirm_seconds: Optional[float] = None,
        seated_fast_confirm_min_conf: float = 0.65,
    ) -> None:
        self.occupy_confirm_seconds = occupy_confirm_seconds
        self.vacate_confirm_seconds = vacate_confirm_seconds
        self.grace_period_seconds = grace_period_seconds
        self.confirm_grace_seconds = (
            confirm_grace_seconds if confirm_grace_seconds is not None else grace_period_seconds
        )
        self.seated_fast_confirm_seconds = seated_fast_confirm_seconds
        self.seated_fast_confirm_min_conf = seated_fast_confirm_min_conf
        self._states: Dict[str, TableTemporalState] = {}

    def update_timings(
        self,
        occupy_confirm_seconds: float,
        vacate_confirm_seconds: float,
        grace_period_seconds: float,
        confirm_grace_seconds: float | None = None,
    ) -> None:
        self.occupy_confirm_seconds = occupy_confirm_seconds
        self.vacate_confirm_seconds = vacate_confirm_seconds
        self.grace_period_seconds = grace_period_seconds
        self.confirm_grace_seconds = (
            confirm_grace_seconds if confirm_grace_seconds is not None else grace_period_seconds
        )

    def seed_occupied(self, table_id: str, people_count: int, now_ts: float) -> None:
        """Preserve already-confirmed occupancy immediately across autonomous join/split logical ID transitions."""
        if people_count <= 0:
            return
        st = self._states.get(table_id)
        if st is None:
            st = TableTemporalState(table_id=table_id)
            self._states[table_id] = st
        if not st.occupied:
            st.phase = ConfirmationPhase.OCCUPIED
            st.occupied = True
            st.people_count = people_count
            st.last_seen_occupied_ts = now_ts
            st.candidate_since = None
            st.last_seen_empty_ts = None

    def inherit_occupancy(
        self,
        from_table_ids: Sequence[str],
        to_table_id: str,
        people_count: int,
        now_ts: float,
    ) -> None:
        """Transfer confirmed occupancy state across logical join/separation transitions."""
        if people_count <= 0:
            return
        if any(self._states.get(fid) is not None and self._states[fid].occupied for fid in from_table_ids):
            self.seed_occupied(to_table_id, people_count, now_ts)

    def prune_tables(self, active_table_ids: Sequence[str] | set[str]) -> None:
        """Drop temporal states for retired logical/table IDs so reappearing IDs start clean."""
        keep = set(active_table_ids)
        for tid in [k for k in self._states if k not in keep]:
            self._states.pop(tid, None)

    def evaluate(
        self,
        table_id: str,
        raw_people_count: int,
        avg_confidence: float,
        now_ts: float,
    ) -> TableEvaluation:
        state = self._states.get(table_id)
        if state is None:
            state = TableTemporalState(table_id=table_id)
            self._states[table_id] = state

        has_person = raw_people_count > 0
        prev_occupied = state.occupied
        reason = "steady"

        if state.phase == ConfirmationPhase.VACANT:
            if has_person:
                state.phase = ConfirmationPhase.CONFIRMING_OCCUPIED
                state.candidate_since = now_ts
                state.last_seen_occupied_ts = now_ts
                reason = f"person detected; confirming ({self.occupy_confirm_seconds:.1f}s)"
            else:
                state.people_count = 0

        elif state.phase == ConfirmationPhase.CONFIRMING_OCCUPIED:
            if has_person:
                state.last_seen_occupied_ts = now_ts
                cand_start = state.candidate_since if state.candidate_since is not None else now_ts
                elapsed = now_ts - cand_start
                req_confirm = self.occupy_confirm_seconds
                if (
                    self.seated_fast_confirm_seconds is not None
                    and avg_confidence >= self.seated_fast_confirm_min_conf
                ):
                    req_confirm = min(req_confirm, self.seated_fast_confirm_seconds)
                if elapsed >= req_confirm:
                    state.phase = ConfirmationPhase.OCCUPIED
                    state.occupied = True
                    state.people_count = raw_people_count
                    state.candidate_since = None
                    reason = f"occupancy confirmed after {elapsed:.1f}s"
                else:
                    reason = f"confirming occupancy ({elapsed:.1f}/{req_confirm:.1f}s)"
            else:
                # Allow brief occlusion / detection drop within configured confirmation grace window
                last_seen = state.last_seen_occupied_ts if state.last_seen_occupied_ts is not None else now_ts
                gap = now_ts - last_seen
                if gap > self.confirm_grace_seconds:
                    state.phase = ConfirmationPhase.VACANT
                    state.candidate_since = None
                    state.people_count = 0
                    reason = "transient presence cleared (likely passing staff)"
                else:
                    reason = "brief detection gap inside grace window"

        elif state.phase == ConfirmationPhase.OCCUPIED:
            if has_person:
                state.last_seen_occupied_ts = now_ts
                state.people_count = raw_people_count
                reason = f"occupied ({raw_people_count} person(s))"
            else:
                state.phase = ConfirmationPhase.CONFIRMING_VACANT
                state.candidate_since = now_ts
                state.last_seen_empty_ts = now_ts
                reason = f"table empty; starting vacate confirmation ({self.vacate_confirm_seconds:.1f}s)"

        elif state.phase == ConfirmationPhase.CONFIRMING_VACANT:
            if has_person:
                # Customer returned within vacate confirmation window
                state.phase = ConfirmationPhase.OCCUPIED
                state.candidate_since = None
                state.last_seen_occupied_ts = now_ts
                state.people_count = raw_people_count
                reason = "guest returned within vacate grace period"
            else:
                cand_start = state.candidate_since if state.candidate_since is not None else now_ts
                elapsed_empty = now_ts - cand_start
                if elapsed_empty >= self.vacate_confirm_seconds:
                    state.phase = ConfirmationPhase.VACANT
                    state.occupied = False
                    state.people_count = 0
                    state.candidate_since = None
                    reason = f"vacancy confirmed after {elapsed_empty:.1f}s"
                else:
                    reason = f"confirming vacancy ({elapsed_empty:.1f}/{self.vacate_confirm_seconds:.1f}s)"

        return TableEvaluation(
            table_id=table_id,
            occupied=state.occupied,
            people_count=state.people_count if state.occupied else raw_people_count,
            confidence=avg_confidence,
            phase=state.phase,
            changed=(state.occupied != prev_occupied),
            reason=reason,
        )
