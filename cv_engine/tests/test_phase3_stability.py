"""Phase 3 Priority 3: Extended occupancy stability regression tests."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.geometry import OccupancySensitivity, PersonBox, assign_people_to_tables
from cv_engine.state_machine import TemporalOccupancyTracker


def test_extended_60s_multi_table_stability_and_transitions() -> None:
    """
    Verify 60-second continuous timeline with:
    - Waiter walking & standing near T1 edge (no false occupy)
    - Guests entering T1 & T3 (delayed confirm respected)
    - Temporary 2s detection dropout during occupancy & 6s absence (< 12s vacate)
    - Guest moving from T1 to T2 (zero dual-occupancy from single person)
    """
    polys = {
        "T1": [(0.06, 0.10), (0.36, 0.10), (0.36, 0.45), (0.06, 0.45)],
        "T2": [(0.42, 0.10), (0.72, 0.10), (0.72, 0.45), (0.42, 0.45)],
        "T3": [(0.06, 0.55), (0.36, 0.55), (0.36, 0.90), (0.06, 0.90)],
    }
    tracker = TemporalOccupancyTracker(
        occupy_confirm_seconds=5.0,
        vacate_confirm_seconds=12.0,
        grace_period_seconds=6.0,
    )

    transitions = {tid: 0 for tid in polys}
    prev_occ = {tid: False for tid in polys}

    # Simulate 1 Hz ticks over t = 0..75s
    for t in range(0, 76):
        people = []
        if 0 <= t < 8:
            # Waiter stands beside T1 outer right edge (aspect > 2.0, center outside core)
            people.append(PersonBox(0.32, 0.12, 0.42, 0.46, 0.88))
        if 10 <= t < 25 or 31 <= t < 45:
            # 2 seated guests inside T1 (absent 25..30s = 6s < 12s vacate)
            if t not in {18, 19}:  # 2s detection dropout
                people.append(PersonBox(0.12, 0.18, 0.22, 0.38, 0.90))
                people.append(PersonBox(0.24, 0.18, 0.33, 0.38, 0.89))
        if 12 <= t < 65:
            # 3 seated guests at T3 continuously
            people.append(PersonBox(0.10, 0.62, 0.18, 0.82, 0.91))
            people.append(PersonBox(0.20, 0.60, 0.28, 0.80, 0.88))
            people.append(PersonBox(0.27, 0.65, 0.34, 0.84, 0.87))
        if t == 46:
            # Person walking across tight boundary between T1 and T2
            people.append(PersonBox(0.32, 0.18, 0.46, 0.38, 0.90))
        if 48 <= t < 75:
            # Guest settles into T2
            people.append(PersonBox(0.50, 0.18, 0.62, 0.38, 0.92))

        assigned = assign_people_to_tables(people, polys, sensitivity=OccupancySensitivity.BALANCED)
        # Never allow a single person to occupy multiple tables
        total_assigned = sum(len(v) for v in assigned.values())
        assert total_assigned <= len(people)

        for tid in polys:
            matched = assigned[tid]
            ev = tracker.evaluate(tid, len(matched), 0.9 if matched else 0.0, float(t))
            if ev.occupied != prev_occ[tid]:
                transitions[tid] += 1
                prev_occ[tid] = ev.occupied

        # Assertions at key milestones
        if t == 9:
            assert prev_occ["T1"] is False  # Waiter did NOT occupy T1
        if t == 14:
            assert prev_occ["T1"] is False  # 10..14s < 5s confirm delay
        if t == 16:
            assert prev_occ["T1"] is True
        if t == 30:
            assert prev_occ["T1"] is True   # Survived 6s absence (< 12s vacate)
        if t == 56:
            assert prev_occ["T1"] is True   # 45..56s < 12s vacate
        if t == 58:
            assert prev_occ["T1"] is False  # Vacated after >= 12s
            assert prev_occ["T2"] is True   # Seated at T2 after >= 5s
        if t == 60:
            assert prev_occ["T3"] is True

    # Clean, minimal transition counts (no oscillation/flicker):
    # T1: False->True->False (2), T2: False->True (1), T3: False->True (1)
    assert transitions == {"T1": 2, "T2": 1, "T3": 1}
