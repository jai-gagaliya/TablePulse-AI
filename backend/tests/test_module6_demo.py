"""Module 6 verification: Isolated Demo Mode seeding, simulation controls, and separation from CV."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.main import create_app


def test_demo_mode_seeding_and_simulations(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / "test_mod6.db"),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret-token",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r_setup = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Demo Bistro",
                "admin_name": "Admin",
                "admin_email": "admin@demo.test",
                "admin_password": "Password123!",
            },
        )
        token = r_setup.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Activate Demo Mode -> seeds 12 tables, demo cameras, waitlist, reservations
        r_act = client.post("/api/demo/activate", headers=headers)
        assert r_act.status_code == 200
        assert r_act.json()["demo_mode_active"] is True

        ov = client.get("/api/dashboard/overview", headers=headers).json()
        assert ov["system_mode"] == "DEMO"
        assert ov["demo_mode_active"] is True
        assert ov["total_tables"] == 12

        # Demo cameras cannot be passed to real CV start endpoint
        cams = client.get("/api/cameras", headers=headers).json()
        assert len(cams) == 2
        assert all(c["source_type"] == "demo" for c in cams)
        r_bad_cv = client.post(f"/api/cameras/{cams[0]['id']}/start-cv", headers=headers)
        assert r_bad_cv.status_code == 400

        # Simulate occupy, vacate, cleaning, camera disconnect/reconnect
        r_occ = client.post("/api/demo/simulate/occupy", headers=headers, json={})
        assert r_occ.status_code == 200
        assert r_occ.json()["table"]["status"] == "OCCUPIED"
        assert r_occ.json()["table"]["status_source"] == "DEMO_SIM"

        r_vac = client.post("/api/demo/simulate/vacate", headers=headers, json={"needs_cleaning": True})
        assert r_vac.status_code == 200
        assert r_vac.json()["table"]["status"] == "NEEDS_CLEANING"

        r_disc = client.post("/api/demo/simulate/camera-disconnect", headers=headers, json={})
        assert r_disc.status_code == 200
        assert r_disc.json()["status"] == "DISCONNECTED"

        r_reconn = client.post("/api/demo/simulate/camera-reconnect", headers=headers, json={})
        assert r_reconn.status_code == 200
        assert r_reconn.json()["status"] == "DEMO"

        notifs = client.get("/api/notifications", headers=headers).json()
        assert any(n["title"].startswith("[DEMO]") for n in notifs)

        # Deactivate Demo Mode
        r_deact = client.post("/api/demo/deactivate", headers=headers)
        assert r_deact.status_code == 200
        assert r_deact.json()["demo_mode_active"] is False
