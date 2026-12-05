"""Stage F integration tests: SQLite schema migration, StateManager layout reconciliation, and API endpoints."""

from __future__ import annotations

import os
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app


def _setup_and_login(client: TestClient) -> dict:
    boot = client.get("/api/auth/bootstrap-status").json()
    if not boot["initialized"]:
        resp = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Layout Test Bistro",
                "admin_name": "Owner",
                "admin_email": "owner@layout.test",
                "admin_password": "password123",
            },
        )
        assert resp.status_code in (200, 201)
    login = client.post("/api/auth/login", json={"email": "owner@layout.test", "password": "password123"})
    assert login.status_code == 200
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_state_manager_apply_layout_join_relocate_split_preserves_occupancy(tmp_path) -> None:
    app = create_app(Settings(sqlite_path=str(tmp_path / "stage_f.db")))
    with TestClient(app) as client:
        headers = _setup_and_login(client)
        cam_resp = client.post(
            "/api/cameras",
            headers=headers,
            json={
                "name": "Main Hall Overhead",
                "zone": "Main Dining",
                "source_type": "video_file",
                "stream_url": "data/test_videos/Restoracio_en_Limo_CC_BY_SA_4.0.webm",
                "fps_target": 4.0,
            },
        )
        assert cam_resp.status_code in (200, 201)
        cam_id = cam_resp.json()["id"]
        rest = app.state.store.get_default_restaurant()
        assert rest is not None
        rid = rest["id"]
        sm = app.state.state_manager

        # 1. Autonomous discovery of T1 (occupied) and T2 (available)
        t1_poly = [(0.10, 0.25), (0.22, 0.25), (0.22, 0.42), (0.10, 0.42)]
        t2_poly = [(0.35, 0.25), (0.47, 0.25), (0.47, 0.42), (0.35, 0.42)]
        sm.apply_layout_update(
            restaurant_id=rid,
            camera_id=cam_id,
            logical_tables=[
                {
                    "logical_id": "T1",
                    "physical_ids": ["T1"],
                    "is_merged": False,
                    "layout_state": "ACTIVE",
                    "floor_x": 13.0,
                    "floor_y": 27.5,
                    "floor_w": 11.0,
                    "floor_h": 14.6,
                    "capacity": 4,
                    "occupancy_polygon_norm": t1_poly,
                    "per_physical_counts": {"T1": 2},
                    "detected_people_count": 2,
                },
                {
                    "logical_id": "T2",
                    "physical_ids": ["T2"],
                    "is_merged": False,
                    "layout_state": "ACTIVE",
                    "floor_x": 35.5,
                    "floor_y": 27.5,
                    "floor_w": 11.0,
                    "floor_h": 14.6,
                    "capacity": 4,
                    "occupancy_polygon_norm": t2_poly,
                    "per_physical_counts": {"T2": 0},
                    "detected_people_count": 0,
                },
            ],
            events=[{"event_type": "TABLE_DISCOVERED", "logical_id": "T1", "reason": "Discovered T1"}],
        )

        tables = client.get("/api/tables", headers=headers).json()
        by_num = {t["table_number"]: t for t in tables if t["camera_id"] == cam_id}
        assert by_num["T1"]["status"] == "OCCUPIED"
        assert by_num["T1"]["detected_people_count"] == 2
        assert by_num["T2"]["status"] == "AVAILABLE"
        t1_orig_started = by_num["T1"]["occupied_since"]

        # 2. T1 and T2 join -> T1+T2 (capacity 8, preserves T1 occupancy, records event)
        sm.apply_layout_update(
            restaurant_id=rid,
            camera_id=cam_id,
            logical_tables=[
                {
                    "logical_id": "T1+T2",
                    "physical_ids": ["T1", "T2"],
                    "is_merged": True,
                    "layout_state": "MERGED",
                    "floor_x": 22.0,
                    "floor_y": 27.5,
                    "floor_w": 22.0,
                    "floor_h": 14.6,
                    "capacity": 8,
                    "occupancy_polygon_norm": [(0.20, 0.25), (0.44, 0.25), (0.44, 0.42), (0.20, 0.42)],
                    "per_physical_counts": {"T1": 2, "T2": 0},
                    "detected_people_count": 2,
                    "occupancy_uncertain": False,
                }
            ],
            events=[{"event_type": "TABLE_JOINED", "logical_id": "T1+T2", "reason": "Joined T1+T2"}],
        )

        tables2 = client.get("/api/tables", headers=headers).json()
        cam_tables2 = [t for t in tables2 if t["camera_id"] == cam_id]
        assert [t["table_number"] for t in cam_tables2] == ["T1+T2"]
        merged_tbl = cam_tables2[0]
        assert merged_tbl["is_merged"] is True
        assert merged_tbl["capacity"] == 8
        assert merged_tbl["constituent_physical_ids"] == ["T1", "T2"]
        assert merged_tbl["status"] == "OCCUPIED"
        assert merged_tbl["occupied_since"] == t1_orig_started

        # 3. T1+T2 separates back -> T1 stays occupied (2 guests), T2 is AVAILABLE (0 guests)
        sm.apply_layout_update(
            restaurant_id=rid,
            camera_id=cam_id,
            logical_tables=[
                {
                    "logical_id": "T1",
                    "physical_ids": ["T1"],
                    "is_merged": False,
                    "layout_state": "SEPARATED",
                    "floor_x": 13.0,
                    "floor_y": 27.5,
                    "floor_w": 11.0,
                    "floor_h": 14.6,
                    "capacity": 4,
                    "occupancy_polygon_norm": t1_poly,
                    "per_physical_counts": {"T1": 2},
                    "detected_people_count": 2,
                },
                {
                    "logical_id": "T2",
                    "physical_ids": ["T2"],
                    "is_merged": False,
                    "layout_state": "SEPARATED",
                    "floor_x": 35.5,
                    "floor_y": 27.5,
                    "floor_w": 11.0,
                    "floor_h": 14.6,
                    "capacity": 4,
                    "occupancy_polygon_norm": t2_poly,
                    "per_physical_counts": {"T2": 0},
                    "detected_people_count": 0,
                },
            ],
            events=[{"event_type": "TABLE_SEPARATED", "logical_id": "T1+T2", "reason": "Separated T1+T2"}],
        )

        tables3 = client.get("/api/tables", headers=headers).json()
        by_num3 = {t["table_number"]: t for t in tables3 if t["camera_id"] == cam_id}
        assert sorted(by_num3.keys()) == ["T1", "T2"]
        assert by_num3["T1"]["status"] == "OCCUPIED"
        assert by_num3["T2"]["status"] == "AVAILABLE"

        events_resp = client.get("/api/tables/layout-events", headers=headers)
        assert events_resp.status_code == 200
        ev_types = {e["event_type"] for e in events_resp.json()}
        assert {"TABLE_JOINED", "TABLE_SEPARATED"}.issubset(ev_types)
