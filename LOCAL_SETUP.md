# TablePulse AI — Local Mac Development & Hosting Guide

Run the full **TablePulse AI** stack locally on macOS (React/Vite UI, FastAPI backend, SQLite database, WebSocket live sync, Demo Mode, Video Testing sandbox, and YOLOv8 CV/autonomous layout pipeline).

---

## 1. Prerequisites

- **macOS** (Apple Silicon or Intel)
- **Python 3.9+** (`python3 --version`; **Python 3.11+ recommended** for pilot/production security dependency patches)
- **Node.js 18+** & **npm** (`node --version`, `npm --version`)
- Optional local directories (gitignored, not committed in source control):
  - `.venv/`: Python virtual environment (FastAPI, Uvicorn, OpenCV, Ultralytics YOLO, Pytest, `pip-audit`)
  - `data/models/`: Local YOLO model weight cache (`yolov8n.pt`, `yolov8s.pt`, `yolov8m.pt`, `yolov8s-seg.pt`, auto-downloaded by Ultralytics if absent on first run unless cached locally)
  - `data/test_videos/`: Optional local sample video clips uploaded via the Video Testing UI
  - `data/tablepulse.db`: Local SQLite database (auto-created cleanly on first launch; preserved automatically if already present)

---

## 2. Installation Instructions (Clean Setup or Reinstall)

From the project root (`<project-root>`):

```bash
# 1. Backend & Computer Vision Python dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements.txt -r cv_engine/requirements.txt

# Optional (needed only for end-to-end Playwright browser verification tests)
.venv/bin/playwright install chromium

# 2. Frontend dependencies
cd frontend
npm install
cd ..
```

---

## 3. First-Time Setup & Environment Configuration

1. *(Optional)* Copy `.env.example` to `.env` if you want custom settings:
   ```bash
   cp .env.example .env
   ```
   If `.env` is omitted, defaults in `backend/app/config.py` apply automatically (`HOST=0.0.0.0` / script overrides to `127.0.0.1`, `PORT=8000`, `SQLITE_PATH=./data/tablepulse.db`).

2. **Database & Runtime Keys Preservation**:
   - Existing `data/tablepulse.db` is **preserved** on startup (schema upgrades use safe additive migrations).
   - Runtime signing keys in `data/.runtime_keys` persist across local restarts in development mode.
   - If you ever launch against a brand-new database file, opening `http://127.0.0.1:5173` presents the initial **Restaurant & Admin Setup** screen before login.

3. **Cached Computer Vision Models**:
   - `YOLOPersonDetector` and `TableDetector` resolve bare weights (`yolov8s.pt`, `yolov8s-seg.pt`, etc.) directly from `data/models/` (auto-downloading on first run if absent).
   - Once weights are cached in `data/models/`, the backend reuses them without re-downloading on subsequent startups.
   - `start_local.sh` also exports `ULTRALYTICS_AUTOINSTALL=false` to prevent unexpected package auto-install checks.

---

## 4. One-Command Startup (Recommended)

Run both the FastAPI backend and Vite frontend cleanly together with prefixed logs, health checks, duplicate-port protection, and clean `Ctrl+C` shutdown:

```bash
cd <project-root>
./start_local.sh
```

What `start_local.sh` handles automatically:
- Fails fast if port `8000` or `5173` is already bound (prevents duplicate instances).
- Unsets `HTTP_PROXY` / `HTTPS_PROXY` in the launcher shell so loopback requests (`/api`, `/ws`, health checks) never get hijacked by a shell proxy.
- Waits for `GET http://127.0.0.1:8000/api/health` and `http://127.0.0.1:5173/` before declaring ready.
- Streams `[backend]` and `[frontend]` logs into your terminal.
- Terminates both processes cleanly on `Ctrl+C`.

---

## 5. Separate Frontend & Backend Startup

Run in **two separate terminals** if you prefer independent logs/restarts:

### Terminal 1 — FastAPI Backend
```bash
cd <project-root>
env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
  ULTRALYTICS_AUTOINSTALL=false \
  .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Terminal 2 — Vite Frontend
```bash
cd <project-root>/frontend
env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy npm run dev
```

*(Alternative static-bundle preview on port `4173` after building)*:
```bash
cd <project-root>/frontend
npm run build && npm run preview
```

---

## 6. Local URLs

- **Web Dashboard UI**: http://127.0.0.1:5173 (or http://localhost:5173)
- **Backend REST API**: http://127.0.0.1:8000
- **Interactive Swagger / OpenAPI Docs**: http://127.0.0.1:8000/docs
- **Health Endpoint**: http://127.0.0.1:8000/api/health
- **Live WebSocket**: `ws://127.0.0.1:5173/ws/live?token=<jwt>` (proxied cleanly by Vite to `ws://127.0.0.1:8000/ws/live`)

---

## 7. Key Environment Variables (`.env.example`)

| Variable | Safe Local Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | Enables local `.runtime_keys` fallback |
| `DB_BACKEND` | `sqlite` | Uses local SQLite (`firestore` also supported) |
| `SQLITE_PATH` | `./data/tablepulse.db` | Local SQLite database path |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Strict explicit browser origins |
| `CV_YOLO_MODEL` | `yolov8s.pt` | Person occupancy detection model |
| `CV_TABLE_MODEL` | `yolov8s-seg.pt` | Phase 4 physical table segmentation model |
| `CV_AUTONOMOUS_LAYOUT` | `true` | Enables autonomous table tracking, joins & splits |
| `CV_OCCUPY_CONFIRM_SECONDS` | `5.0` | Temporal confirmation before marking OCCUPIED |
| `CV_VACATE_CONFIRM_SECONDS` | `12.0` | Confirmation before vacating to NEEDS_CLEANING |

Never commit `.env`, `.runtime_keys`, or real RTSP credentials to source control.

---

## 8. Features Available Locally vs Hardware Required

### Works Immediately Without CCTV Hardware
- **Demo Mode**: Activate from Overview or the top bar to simulate customer occupancy, vacates, cleaning cycles, camera disconnects/reconnects, waitlist flow, and live WebSocket updates (`DEMO MODE` badge clearly indicated).
- **Isolated Video Testing Sandbox**: Upload `.mp4`, `.avi`, `.mov`, `.mkv`, or `.webm` files (or select any local sample clips placed under gitignored `data/test_videos/`), draw table polygons, start the real YOLOv8 + OpenCV pipeline, and inspect live annotated video + occupancy timelines. You can also generate deterministic synthetic test videos cleanly with `.venv/bin/python scripts/evaluation/run_synthetic_suite.py`.
- **Video-File Camera Emulation**: Under Camera Management, add a `video_file` camera pointing to a local video file to test full live pipeline integration.

### Requires Physical Camera / RTSP Source
- **Live RTSP CCTV Streaming**: Connecting `source_type = rtsp` cameras to real NVR/IP camera feeds (`rtsp://user:pass@ip:554/...`) and measuring multi-hour venue accuracy under true ceiling camera angles/lighting requires actual RTSP streams accessible on your LAN.

---

## 9. Verification Commands

```bash
# Run complete backend + CV unit/integration tests
cd <project-root>
PYTHONPATH=. env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
  .venv/bin/pytest backend/tests/ cv_engine/tests/ -v

# Build production frontend bundle (TypeScript check + Vite build)
cd <project-root>/frontend
npm run build
```

---

## 10. How to Stop the Application

- If launched with `./start_local.sh`: press **`Ctrl+C`** in the terminal — both FastAPI and Vite stop cleanly and free ports `8000` and `5173`.
- If launched in separate terminals: press **`Ctrl+C`** in each terminal.
- To check if anything is still listening:
  ```bash
  lsof -nP -iTCP:8000 -iTCP:5173 -sTCP:LISTEN
  ```

---

## 11. Troubleshooting

- **"Port 8000 or 5173 is already in use"**: Inspect with `lsof -nP -iTCP:8000 -iTCP:5173 -sTCP:LISTEN` and terminate the stale PID before restarting.
- **API calls / WebSockets fail when local proxy is set**: Ensure `env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy` is active (already built into `./start_local.sh`).
- **Missing Python packages or Vite modules**: Re-run the install commands in Section 2.
- **Fresh start wanted without losing old data**: Move/backup `data/tablepulse.db` (`mv data/tablepulse.db data/tablepulse.db.bak`) instead of deleting it.
- **Reset local admin password**: Run the local-only password reset helper (`APP_ENV != production` enforced):
  ```bash
  .venv/bin/python scripts/reset_local_password.py --email <your-email>
  ```
