"""Comprehensive 20-scenario controlled synthetic restaurant evaluation suite."""

from __future__ import annotations

from typing import List, Optional

from .models import (
    CameraPerspective,
    LayoutGTEventSpec,
    LightingCondition,
    ObstacleSpec,
    PersonKeyframe,
    PersonSchedule,
    RestaurantSize,
    SceneConfig,
    TableKeyframe,
    TableSchedule,
)


def _static_table(pid: str, cx: float, cy: float, w: float = 0.20, h: float = 0.27, angle: float = 0.0, **kw) -> TableSchedule:
    return TableSchedule(
        physical_id=pid,
        keyframes=[TableKeyframe(0.0, cx, cy, w, h, angle, pid)],
        **kw,
    )


def build_all_20_scenarios(base_seed: int = 100) -> List[SceneConfig]:
    """Build all 20 required synthetic restaurant validation scenarios deterministically."""
    scenarios: List[SceneConfig] = []

    # 1. Empty restaurant
    scenarios.append(
        SceneConfig(
            scenario_id="S01_empty_restaurant",
            title="Empty restaurant",
            description="Small 3-table room with zero people across full sequence.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=8.0,
            seed=base_seed + 1,
            floor_style="warm_tile",
            tables=[
                _static_table("T1", 0.22, 0.48),
                _static_table("T2", 0.52, 0.48),
                _static_table("T3", 0.82, 0.48),
            ],
        )
    )

    # 2. Single occupied table
    scenarios.append(
        SceneConfig(
            scenario_id="S02_single_occupied_table",
            title="Single occupied table",
            description="T1 occupied by 1 seated diner while T2 remains vacant.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=8.0,
            seed=base_seed + 2,
            tables=[_static_table("T1", 0.28, 0.48), _static_table("T2", 0.72, 0.48)],
            people=[
                PersonSchedule("P1", 0, 0.16, [PersonKeyframe(0.0, 0.28, 0.42, True, "seated", "T1", "T1")])
            ],
        )
    )

    # 3. Multiple occupied tables
    scenarios.append(
        SceneConfig(
            scenario_id="S03_multiple_occupied_tables",
            title="Multiple occupied tables",
            description="Medium 4-table room with 3 occupied tables and 1 vacant table.",
            restaurant_size=RestaurantSize.MEDIUM,
            duration_s=9.0,
            seed=base_seed + 3,
            floor_style="oak_wood",
            tables=[
                _static_table("T1", 0.22, 0.30, 0.18, 0.24),
                _static_table("T2", 0.72, 0.30, 0.18, 0.24),
                _static_table("T3", 0.22, 0.72, 0.18, 0.24),
                _static_table("T4", 0.72, 0.72, 0.18, 0.24),
            ],
            people=[
                PersonSchedule("P1", 0, 0.15, [PersonKeyframe(0.0, 0.22, 0.26, True, "seated", "T1", "T1")]),
                PersonSchedule("P2", 1, 0.15, [PersonKeyframe(0.0, 0.72, 0.26, True, "seated", "T2", "T2")]),
                PersonSchedule("P3", 0, 0.15, [PersonKeyframe(0.0, 0.22, 0.68, True, "seated", "T3", "T3")]),
            ],
        )
    )

    # 4. Person walking past vacant table
    scenarios.append(
        SceneConfig(
            scenario_id="S04_person_walking_past_vacant",
            title="Person walking past a vacant table",
            description="Tall pedestrian crosses quickly in front of vacant T1 across aisle without stopping.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=9.0,
            seed=base_seed + 4,
            tables=[_static_table("T1", 0.50, 0.42)],
            people=[
                PersonSchedule(
                    "P_pass",
                    0,
                    0.26,
                    [
                        PersonKeyframe(1.0, 0.10, 0.62, True, "standing", None),
                        PersonKeyframe(5.0, 0.90, 0.62, True, "standing", None),
                        PersonKeyframe(5.25, 0.90, 0.62, False, "standing", None),
                    ],
                )
            ],
        )
    )

    # 5. Waiter approaching table
    scenarios.append(
        SceneConfig(
            scenario_id="S05_waiter_approaching_table",
            title="Waiter approaching a vacant table edge",
            description="Waiter pauses beside outer edge of vacant T1 for ~2.5s then exits.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=10.0,
            seed=base_seed + 5,
            tables=[_static_table("T1", 0.45, 0.48)],
            people=[
                PersonSchedule(
                    "W1",
                    1,
                    0.28,
                    [
                        PersonKeyframe(1.0, 0.18, 0.48, True, "standing", None),
                        PersonKeyframe(2.5, 0.34, 0.48, True, "standing", None),
                        PersonKeyframe(5.0, 0.34, 0.48, True, "standing", None),
                        PersonKeyframe(7.5, 0.85, 0.48, True, "standing", None),
                        PersonKeyframe(8.0, 0.85, 0.48, False, "standing", None),
                    ],
                )
            ],
        )
    )

    # 6. Waiter moving between multiple tables
    scenarios.append(
        SceneConfig(
            scenario_id="S06_waiter_moving_between_tables",
            title="Waiter moving between multiple tables",
            description="Waiter walks aisle between occupied T1 and vacant T2.",
            restaurant_size=RestaurantSize.MEDIUM,
            duration_s=10.0,
            seed=base_seed + 6,
            tables=[_static_table("T1", 0.28, 0.48), _static_table("T2", 0.70, 0.48)],
            people=[
                PersonSchedule("P1", 0, 0.16, [PersonKeyframe(0.0, 0.28, 0.43, True, "seated", "T1", "T1")]),
                PersonSchedule(
                    "W1",
                    1,
                    0.27,
                    [
                        PersonKeyframe(1.0, 0.42, 0.48, True, "standing", None),
                        PersonKeyframe(4.0, 0.49, 0.48, True, "standing", None),
                        PersonKeyframe(7.0, 0.56, 0.48, True, "standing", None),
                    ],
                ),
            ],
        )
    )

    # 7. Multiple people sitting at one table
    scenarios.append(
        SceneConfig(
            scenario_id="S07_multiple_people_single_table",
            title="Multiple people sitting at one table",
            description="Party of 3 seated around T1 (larger footprint).",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=8.0,
            seed=base_seed + 7,
            tables=[_static_table("T1", 0.50, 0.50, 0.26, 0.30)],
            people=[
                PersonSchedule("P1", 0, 0.16, [PersonKeyframe(0.0, 0.42, 0.43, True, "seated", "T1", "T1")]),
                PersonSchedule("P2", 1, 0.16, [PersonKeyframe(0.0, 0.58, 0.43, True, "seated", "T1", "T1")]),
                PersonSchedule("P3", 0, 0.15, [PersonKeyframe(0.0, 0.50, 0.52, True, "seated", "T1", "T1")]),
            ],
        )
    )

    # 8. People at adjacent tables
    scenarios.append(
        SceneConfig(
            scenario_id="S08_people_at_adjacent_tables",
            title="People sitting at adjacent close tables",
            description="Closely spaced T1 & T2 (gap ~0.06) each occupied without false merge.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=9.0,
            seed=base_seed + 8,
            tables=[_static_table("T1", 0.36, 0.48, 0.20, 0.27), _static_table("T2", 0.63, 0.48, 0.20, 0.27)],
            people=[
                PersonSchedule("P1", 0, 0.16, [PersonKeyframe(0.0, 0.36, 0.43, True, "seated", "T1", "T1")]),
                PersonSchedule("P2", 1, 0.16, [PersonKeyframe(0.0, 0.63, 0.43, True, "seated", "T2", "T2")]),
            ],
        )
    )

    # 9. Partial human occlusion
    scenarios.append(
        SceneConfig(
            scenario_id="S09_partial_human_occlusion",
            title="Partial human occlusion at table",
            description="Vertical screen partially occludes seated diner (~40% width) on T1.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=8.0,
            seed=base_seed + 9,
            tables=[_static_table("T1", 0.45, 0.48)],
            people=[PersonSchedule("P1", 1, 0.17, [PersonKeyframe(0.0, 0.45, 0.43, True, "seated", "T1", "T1")])],
            obstacles=[ObstacleSpec((0.40, 0.32, 0.45, 0.54), color_bgr=(72, 76, 84))],
        )
    )

    # 10. Partial table occlusion
    scenarios.append(
        SceneConfig(
            scenario_id="S10_partial_table_occlusion",
            title="Partial dining-table occlusion",
            description="Architectural column covers ~35% of T2 while T1 remains fully visible.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=8.0,
            seed=base_seed + 10,
            tables=[_static_table("T1", 0.25, 0.48), _static_table("T2", 0.70, 0.48)],
            obstacles=[ObstacleSpec((0.68, 0.30, 0.76, 0.65), color_bgr=(92, 95, 102))],
        )
    )

    # 11. Person entering frame & sitting down
    scenarios.append(
        SceneConfig(
            scenario_id="S11_person_entering_frame",
            title="Person entering camera frame and seating",
            description="Guest walks from left border (t=0s) to T1 (t=3s) and stays seated until t=10s.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=10.0,
            seed=base_seed + 11,
            tables=[_static_table("T1", 0.52, 0.48)],
            people=[
                PersonSchedule(
                    "P1",
                    0,
                    0.18,
                    [
                        PersonKeyframe(0.5, 0.10, 0.46, True, "standing", None),
                        PersonKeyframe(3.0, 0.52, 0.43, True, "seated", "T1", "T1"),
                        PersonKeyframe(10.0, 0.52, 0.43, True, "seated", "T1", "T1"),
                    ],
                )
            ],
        )
    )

    # 12. Person leaving frame (seated -> vacate)
    scenarios.append(
        SceneConfig(
            scenario_id="S12_person_leaving_frame",
            title="Seated guest leaving table and exiting frame",
            description="Guest sits at T1 (0..4s), stands and exits right (4..6.5s); T1 stays vacant until 13s.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=13.0,
            seed=base_seed + 12,
            tables=[_static_table("T1", 0.42, 0.48)],
            people=[
                PersonSchedule(
                    "P1",
                    1,
                    0.18,
                    [
                        PersonKeyframe(0.0, 0.42, 0.43, True, "seated", "T1", "T1"),
                        PersonKeyframe(4.0, 0.42, 0.43, True, "seated", "T1", "T1"),
                        PersonKeyframe(6.5, 0.92, 0.48, True, "standing", None),
                        PersonKeyframe(6.75, 0.92, 0.48, False, "standing", None),
                    ],
                )
            ],
        )
    )

    # 13. Table joining (T1 + T2 -> T1+T2 while occupied)
    scenarios.append(
        SceneConfig(
            scenario_id="S13_table_joining",
            title="Autonomous table joining (T1 + T2 -> T1+T2)",
            description="Separated T1 & T2 push together cleanly at t=4.0s while T1 is occupied.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=11.0,
            seed=base_seed + 13,
            tables=[
                TableSchedule(
                    "T1",
                    [
                        TableKeyframe(0.0, 0.28, 0.48, 0.20, 0.27, 0.0, "T1"),
                        TableKeyframe(2.5, 0.28, 0.48, 0.20, 0.27, 0.0, "T1"),
                        TableKeyframe(4.0, 0.395, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(11.0, 0.395, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                    ],
                ),
                TableSchedule(
                    "T2",
                    [
                        TableKeyframe(0.0, 0.72, 0.48, 0.20, 0.27, 0.0, "T2"),
                        TableKeyframe(2.5, 0.72, 0.48, 0.20, 0.27, 0.0, "T2"),
                        TableKeyframe(4.0, 0.605, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(11.0, 0.605, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                    ],
                ),
            ],
            people=[
                PersonSchedule(
                    "P1",
                    0,
                    0.16,
                    [
                        PersonKeyframe(0.0, 0.28, 0.43, True, "seated", "T1", "T1"),
                        PersonKeyframe(2.5, 0.28, 0.43, True, "seated", "T1", "T1"),
                        PersonKeyframe(4.0, 0.395, 0.43, True, "seated", "T1", "T1+T2"),
                        PersonKeyframe(11.0, 0.395, 0.43, True, "seated", "T1", "T1+T2"),
                    ],
                )
            ],
            expected_transitions=[LayoutGTEventSpec("TABLE_JOINED", 4.0, ("T1", "T2"), "T1+T2")],
        )
    )

    # 14. Table separation (T1+T2 -> T1, T2)
    scenarios.append(
        SceneConfig(
            scenario_id="S14_table_separation",
            title="Autonomous table separation (T1+T2 -> T1, T2)",
            description="Joined T1+T2 pulls apart at t=4.0s back into independent T1 (occupied) and T2 (vacant).",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=11.0,
            seed=base_seed + 14,
            tables=[
                TableSchedule(
                    "T1",
                    [
                        TableKeyframe(0.0, 0.395, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(3.0, 0.395, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(4.2, 0.26, 0.48, 0.20, 0.27, 0.0, "T1"),
                        TableKeyframe(11.0, 0.26, 0.48, 0.20, 0.27, 0.0, "T1"),
                    ],
                ),
                TableSchedule(
                    "T2",
                    [
                        TableKeyframe(0.0, 0.605, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(3.0, 0.605, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(4.2, 0.74, 0.48, 0.20, 0.27, 0.0, "T2"),
                        TableKeyframe(11.0, 0.74, 0.48, 0.20, 0.27, 0.0, "T2"),
                    ],
                ),
            ],
            people=[
                PersonSchedule(
                    "P1",
                    1,
                    0.16,
                    [
                        PersonKeyframe(0.0, 0.395, 0.43, True, "seated", "T1", "T1+T2"),
                        PersonKeyframe(3.0, 0.395, 0.43, True, "seated", "T1", "T1+T2"),
                        PersonKeyframe(4.2, 0.26, 0.43, True, "seated", "T1", "T1"),
                        PersonKeyframe(11.0, 0.26, 0.43, True, "seated", "T1", "T1"),
                    ],
                )
            ],
            expected_transitions=[LayoutGTEventSpec("TABLE_SEPARATED", 4.2, ("T1", "T2"), "T1+T2")],
        )
    )

    # 15. Repeated joining and separation cycle
    scenarios.append(
        SceneConfig(
            scenario_id="S15_repeated_join_and_separation",
            title="Repeated joining and separation lifecycle",
            description="T1+T2 separate -> join -> separate -> rejoin across 18s.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=18.0,
            seed=base_seed + 15,
            tables=[
                TableSchedule(
                    "T1",
                    [
                        TableKeyframe(0.0, 0.26, 0.48, 0.20, 0.27, 0.0, "T1"),
                        TableKeyframe(2.0, 0.26, 0.48, 0.20, 0.27, 0.0, "T1"),
                        TableKeyframe(3.0, 0.395, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(7.5, 0.395, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(8.5, 0.26, 0.48, 0.20, 0.27, 0.0, "T1"),
                        TableKeyframe(13.0, 0.26, 0.48, 0.20, 0.27, 0.0, "T1"),
                        TableKeyframe(14.0, 0.395, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(18.0, 0.395, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                    ],
                ),
                TableSchedule(
                    "T2",
                    [
                        TableKeyframe(0.0, 0.74, 0.48, 0.20, 0.27, 0.0, "T2"),
                        TableKeyframe(2.0, 0.74, 0.48, 0.20, 0.27, 0.0, "T2"),
                        TableKeyframe(3.0, 0.605, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(7.5, 0.605, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(8.5, 0.74, 0.48, 0.20, 0.27, 0.0, "T2"),
                        TableKeyframe(13.0, 0.74, 0.48, 0.20, 0.27, 0.0, "T2"),
                        TableKeyframe(14.0, 0.605, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                        TableKeyframe(18.0, 0.605, 0.48, 0.20, 0.27, 0.0, "T1+T2"),
                    ],
                ),
            ],
            expected_transitions=[
                LayoutGTEventSpec("TABLE_JOINED", 3.0, ("T1", "T2"), "T1+T2"),
                LayoutGTEventSpec("TABLE_SEPARATED", 8.5, ("T1", "T2"), "T1+T2"),
                LayoutGTEventSpec("TABLE_JOINED", 14.0, ("T1", "T2"), "T1+T2"),
            ],
        )
    )

    # 16. Multiple simultaneous arrangements (5 tables, angled perspective, mixed join & rotate)
    scenarios.append(
        SceneConfig(
            scenario_id="S16_multiple_simultaneous_arrangements",
            title="Multiple simultaneous table arrangements",
            description="Medium/Large room with T1+T2 joined top-left, rotated T3 top-right, moving T4 bottom.",
            restaurant_size=RestaurantSize.LARGE,
            duration_s=10.0,
            seed=base_seed + 16,
            perspective=CameraPerspective.ANGLED_MILD,
            floor_style="cool_slate",
            tables=[
                TableSchedule(
                    "T1",
                    [
                        TableKeyframe(0.0, 0.20, 0.28, 0.16, 0.22, 0.0, "T1"),
                        TableKeyframe(3.0, 0.26, 0.28, 0.16, 0.22, 0.0, "T1+T2"),
                        TableKeyframe(10.0, 0.26, 0.28, 0.16, 0.22, 0.0, "T1+T2"),
                    ],
                ),
                TableSchedule(
                    "T2",
                    [
                        TableKeyframe(0.0, 0.49, 0.28, 0.16, 0.22, 0.0, "T2"),
                        TableKeyframe(3.0, 0.43, 0.28, 0.16, 0.22, 0.0, "T1+T2"),
                        TableKeyframe(10.0, 0.43, 0.28, 0.16, 0.22, 0.0, "T1+T2"),
                    ],
                ),
                _static_table("T3", 0.78, 0.30, 0.17, 0.22, angle=14.0),
                TableSchedule(
                    "T4",
                    [
                        TableKeyframe(0.0, 0.25, 0.73, 0.17, 0.22, 0.0, "T4"),
                        TableKeyframe(4.0, 0.42, 0.73, 0.17, 0.22, 0.0, "T4"),
                    ],
                ),
                _static_table("T5", 0.76, 0.73, 0.17, 0.22, cloth_color_bgr=(70, 90, 145)),
            ],
            people=[
                PersonSchedule("P1", 0, 0.14, [PersonKeyframe(0.0, 0.78, 0.26, True, "seated", "T3", "T3")]),
                PersonSchedule("P2", 1, 0.14, [PersonKeyframe(0.0, 0.76, 0.69, True, "seated", "T5", "T5")]),
            ],
            expected_transitions=[LayoutGTEventSpec("TABLE_JOINED", 3.0, ("T1", "T2"), "T1+T2")],
        )
    )

    # 17. Low-light environment
    scenarios.append(
        SceneConfig(
            scenario_id="S17_low_light_environment",
            title="Dim evening restaurant lighting",
            description="Brightness scaled to 0.36x with shadows; T1 occupied, T2 vacant.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=8.0,
            seed=base_seed + 17,
            lighting=LightingCondition.DIM,
            floor_style="oak_wood",
            tables=[_static_table("T1", 0.28, 0.48), _static_table("T2", 0.72, 0.48)],
            people=[PersonSchedule("P1", 0, 0.16, [PersonKeyframe(0.0, 0.28, 0.43, True, "seated", "T1", "T1")])],
        )
    )

    # 18. Crowded large restaurant (6 tables, 7 seated guests + 2 walking waiters)
    scenarios.append(
        SceneConfig(
            scenario_id="S18_crowded_restaurant",
            title="Crowded large 6-table dining room",
            description="High density scene: 6 tables, 7 seated patrons, 2 walking servers across aisles.",
            restaurant_size=RestaurantSize.LARGE,
            duration_s=9.0,
            seed=base_seed + 18,
            floor_style="warm_tile",
            tables=[
                _static_table("T1", 0.18, 0.28, 0.16, 0.21),
                _static_table("T2", 0.50, 0.28, 0.16, 0.21),
                _static_table("T3", 0.82, 0.28, 0.16, 0.21),
                _static_table("T4", 0.18, 0.72, 0.16, 0.21),
                _static_table("T5", 0.50, 0.72, 0.16, 0.21),
                _static_table("T6", 0.82, 0.72, 0.16, 0.21),
            ],
            people=[
                PersonSchedule("P1", 0, 0.13, [PersonKeyframe(0.0, 0.16, 0.24, True, "seated", "T1", "T1")]),
                PersonSchedule("P2", 1, 0.13, [PersonKeyframe(0.0, 0.21, 0.24, True, "seated", "T1", "T1")]),
                PersonSchedule("P3", 0, 0.13, [PersonKeyframe(0.0, 0.50, 0.24, True, "seated", "T2", "T2")]),
                PersonSchedule("P4", 1, 0.13, [PersonKeyframe(0.0, 0.82, 0.24, True, "seated", "T3", "T3")]),
                PersonSchedule("P5", 0, 0.13, [PersonKeyframe(0.0, 0.18, 0.68, True, "seated", "T4", "T4")]),
                PersonSchedule("P6", 1, 0.13, [PersonKeyframe(0.0, 0.47, 0.68, True, "seated", "T5", "T5")]),
                PersonSchedule("P7", 0, 0.13, [PersonKeyframe(0.0, 0.53, 0.68, True, "seated", "T5", "T5")]),
                PersonSchedule(
                    "W1",
                    1,
                    0.22,
                    [PersonKeyframe(0.0, 0.34, 0.50, True, "standing", None), PersonKeyframe(9.0, 0.68, 0.50, True, "standing", None)],
                ),
                PersonSchedule(
                    "W2",
                    0,
                    0.22,
                    [PersonKeyframe(0.0, 0.68, 0.28, True, "standing", None), PersonKeyframe(9.0, 0.34, 0.72, True, "standing", None)],
                ),
            ],
        )
    )

    # 19. Camera noise, blur & 640x360 resolution degradation
    scenarios.append(
        SceneConfig(
            scenario_id="S19_camera_noise_degradation",
            title="Camera noise, blur & 640x360 resolution",
            description="Gaussian sensor noise sigma=18, blur ksize=3, lower 640x360 frame resolution.",
            restaurant_size=RestaurantSize.SMALL,
            width=640,
            height=360,
            duration_s=8.0,
            seed=base_seed + 19,
            noise_sigma=18.0,
            blur_ksize=3,
            tables=[_static_table("T1", 0.30, 0.48, 0.22, 0.30), _static_table("T2", 0.72, 0.48, 0.22, 0.30)],
            people=[PersonSchedule("P1", 0, 0.18, [PersonKeyframe(0.0, 0.30, 0.43, True, "seated", "T1", "T1")])],
        )
    )

    # 20. Temporary camera dropout / detection failure and recovery
    scenarios.append(
        SceneConfig(
            scenario_id="S20_temporary_detection_failure_recovery",
            title="Temporary signal failure & recovery",
            description="1.5s frame blackout (t=4.5..6.0s) mid-occupancy tests FSM grace and tracker survival.",
            restaurant_size=RestaurantSize.SMALL,
            duration_s=10.0,
            seed=base_seed + 20,
            blackout_windows=[(4.5, 6.0)],
            tables=[_static_table("T1", 0.30, 0.48), _static_table("T2", 0.72, 0.48)],
            people=[PersonSchedule("P1", 0, 0.16, [PersonKeyframe(0.0, 0.30, 0.43, True, "seated", "T1", "T1")])],
        )
    )

    return scenarios


def get_scenario_by_id(scenario_id: str, base_seed: int = 100) -> Optional[SceneConfig]:
    for sc in build_all_20_scenarios(base_seed=base_seed):
        if sc.scenario_id == scenario_id:
            return sc
    return None
