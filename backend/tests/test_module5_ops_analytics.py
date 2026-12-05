"""Module 5 verification: Waitlist predictions, ready-to-seat notifications, reservations, and real analytics."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.main import create_app


def test_waitlist_predictions_reservations_and_analytics(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / "test_mod5.db"),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret-token",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r_setup = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Cedar Bistro",
                "admin_name": "Admin",
                "admin_email": "admin@cedar.test",
                "admin_password": "Password123!",
                "receptionist_name": "Host",
                "receptionist_email": "host@cedar.test",
                "receptionist_password": "Password123!",
            },
        )
        admin_token = r_setup.json()["access_token"]
        rest_id = r_setup.json()["user"]["restaurant_id"]
        host_token = client.post(
            "/api/auth/login",
            json={"email": "host@cedar.test", "password": "Password123!"},
        ).json()["access_token"]

        # Create 2 tables
        t1 = client.post(
            "/api/tables",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"table_number": "T1", "capacity": 4, "zone": "Main Dining"},
        ).json()
        t2 = client.post(
            "/api/tables",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"table_number": "T2", "capacity": 2, "zone": "Patio"},
        ).json()

        # Occupy T1 and reserve T2
        client.post(
            f"/api/tables/{t1['id']}/status",
            headers={"Authorization": f"Bearer {host_token}"},
            json={"status": "OCCUPIED", "detected_people_count": 4},
        )
        r_res = client.post(
            "/api/reservations",
            headers={"Authorization": f"Bearer {host_token}"},
            json={
                "guest_name": "Sophia Lin",
                "party_size": 2,
                "reserved_for": (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(),
                "table_id": t2["id"],
                "preferred_zone": "Patio",
            },
        )
        assert r_res.status_code == 201
        assert r_res.json()["table_number"] == "T2"

        # Add party to waitlist needing Main Dining 4-top -> predicted wait > 0
        r_wl = client.post(
            "/api/waitlist",
            headers={"Authorization": f"Bearer {host_token}"},
            json={"guest_name": "Marcus Rivera", "party_size": 4, "preferred_zone": "Main Dining"},
        )
        assert r_wl.status_code == 201
        wl = r_wl.json()
        assert wl["is_prediction"] is True
        assert wl["estimated_wait_minutes"] > 0

        # T1 becomes AVAILABLE -> Marcus automatically marked READY and GUEST_READY notification created
        client.post(
            f"/api/tables/{t1['id']}/status",
            headers={"Authorization": f"Bearer {host_token}"},
            json={"status": "AVAILABLE"},
        )
        wl_list = client.get("/api/waitlist", headers={"Authorization": f"Bearer {host_token}"}).json()
        assert wl_list[0]["status"] == "READY"
        assert wl_list[0]["estimated_wait_minutes"] == 0

        notifs = client.get("/api/notifications", headers={"Authorization": f"Bearer {host_token}"}).json()
        assert any(n["type"] == "GUEST_READY" for n in notifs)

        # Seat Marcus at T1
        r_seat = client.post(
            f"/api/waitlist/{wl['id']}/seat",
            headers={"Authorization": f"Bearer {host_token}"},
            json={"table_id": t1["id"]},
        )
        assert r_seat.status_code == 200
        assert r_seat.json()["status"] == "SEATED"

        # Seed a completed historical session to verify analytics computation
        now = datetime.now(timezone.utc)
        app.state.store.open_occupancy_session(
            {
                "id": "ses_hist_1",
                "restaurant_id": rest_id,
                "table_id": t2["id"],
                "table_number": "T2",
                "started_at": (now - timedelta(minutes=60)).isoformat(),
                "party_size": 2,
                "source": "AI_CV",
            }
        )
        app.state.store.close_active_occupancy_session(
            rest_id,
            t2["id"],
            ended_at=(now - timedelta(minutes=20)).isoformat(),
            duration_seconds=2400,  # 40 mins
        )

        # Receptionist cannot view Analytics
        r_forbid = client.get("/api/analytics?period=daily", headers={"Authorization": f"Bearer {host_token}"})
        assert r_forbid.status_code == 403

        # Admin views real computed analytics
        r_an = client.get("/api/analytics?period=weekly", headers={"Authorization": f"Bearer {admin_token}"})
        assert r_an.status_code == 200
        an = r_an.json()
        assert an["total_sessions"] >= 2
        assert an["customers_served"] >= 6
        assert an["avg_occupancy_duration_minutes"] > 0
        assert len(an["peak_hours"]) == 24
        assert len(an["table_utilization"]) == 2
