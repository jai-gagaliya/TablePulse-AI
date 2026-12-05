# TablePulse AI — Final System Demonstration Guide (`Stage F`)

> **Demonstration Data Policy:** Every step below uses deterministically generated synthetic restaurant videos, simulated Demo Mode events, and seeded fictional customer/POS transactions (`is_demo = 1`). Do **not** use genuine restaurant customer PII or real venue CCTV footage in public demonstrations.

---

## 1. Prerequisites

Ensure setup from [`LOCAL_SETUP.md`](../LOCAL_SETUP.md) is complete:
- `.venv` has Python dependencies installed (`backend/requirements.txt` and `cv_engine/requirements.txt`).
- `frontend/node_modules` and `frontend/dist` are built (`cd frontend && npm install && npm run build`).
- Optional: copy `.env.example` to `.env` (in local `development` mode, runtime keys auto-persist safely in gitignored `data/.runtime_keys` at `0o600`).

---

## 2. Step-by-Step Repeatable Demonstration

### Step 1 — Start the Application & Sign In
1. Launch both servers cleanly from the repository root:
   ```bash
   ./start_local.sh
   ```
   **Expected Output:** Terminal prints `Backend ready. Starting Vite Frontend on http://127.0.0.1:5173 ...` and health check passes (`GET http://127.0.0.1:8000/api/health` -> `{"status": "ok"}`).
2. Open **`http://127.0.0.1:5173`** in your browser:
   - On a clean database (`data/tablepulse.db` empty), complete **Initial Restaurant & Admin Setup** (restaurant name, admin name/email, password).
   - Verify the top header displays **`Live Sync`** (green indicator confirming active `/ws/live` WebSocket sync).

### Step 2 — Load Synthetic Demonstration Data (Floor Plan + Business Intelligence)
1. On **Operations Overview**, click **`Activate Demo Mode`** in the purple **Demo Mode Controls** bar (`Simulated Only — Not Real AI CV`).
   - **Expected Output:** `12` sample tables (`T1`–`T6`, `W1`–`W3`, `P1`–`P2`, `B1`) across `4` zones appear on the Spatial Floor Plan alongside simulated waitlist entries and reservations.
   - *(Tip: Click `Simulate Occupy`, `Simulate Leave`, or `Auto-Cycle` to show live WebSocket KPI and table badge updates without reload, then `Deactivate` when moving to real CV video steps.)*
2. Open **`Intelligence`** in the left navigation -> click **`Demo Dataset`** -> click **`Generate Demo Dataset`** (`Seed = 42`, `Customers = 650`, `Months = 4`).
   - **Expected Output:** An amber banner **`DEMO DATA — SIMULATED`** confirms isolated synthetic records (`650` synthetic Indian restaurant guests, deterministic bills/items). All 4 subtabs (**Business Overview**, **Customer Database**, **Customer Loyalty**, **Bills & Purchase Analytics**) populate immediately with `Recharts` visualizations.

### Step 3 — Generate a Deterministic Synthetic Camera Video (No Real CCTV Required)
Run the synthetic dataset generator to produce reproducible scenes (occupancy + joining/separation) in gitignored `datasets/synthetic/generated/` or `data/test_videos/`:
```bash
PYTHONPATH=. .venv/bin/python scripts/evaluation/run_synthetic_suite.py
```
- Generated `.mp4` videos include `S02_single_occupied_table.mp4`, `S13_table_joining.mp4`, `S14_table_separation.mp4`, and `S15_repeated_join_and_separation.mp4`.

### Step 4 — Connect Test Video Stream & Detect Tables/People (Sandbox or Camera Feed)
1. Navigate to **`Video Testing`** (`External Video Testing Sandbox` — isolated from live restaurant tables):
   - Upload `S02_single_occupied_table.mp4` (or `S13_table_joining.mp4`).
   - Optionally draw a rectangle ROI around a table (`T1`) and click **`Add Region`**, or toggle **`Autonomous Table Layout`** on.
   - Select **`yolov8s.pt`** (or `yolov8n.pt` for faster CPU demo), keep defaults, and click **`Start Detection`**.
   - **Expected Output:**
     - Real-time bounding boxes (`person`, COCO class `0`) and table polygons render on the **Annotated YOLO Detection & Table Regions** canvas.
     - Table occupancy transitions smoothly from `AVAILABLE` -> `OCCUPIED` after confirmation delay (`occupy_confirm_seconds`), never flickering on brief walk-bys.
     - Occupancy timeline and inference metrics (`FPS`, `avg_latency_ms`) update live via `/ws/live`.

### Step 5 — Persistent Physical Table Identity & Autonomous Join / Separation
1. In **`Video Testing`**, load `S13_table_joining.mp4` (or `S14_table_separation.mp4`) with **`Autonomous Table Layout`** enabled and click **`Start Detection`**.
2. **Expected Output:**
   - Physical tracks `T1` and `T2` keep persistent identities (`T1`, `T2`) even while partially occluded.
   - When `T1` and `T2` slide edge-to-edge and stay flush beyond `merge_confirm_seconds`, **`Layout Events`** logs `TABLE_JOINED` and the merged logical card `T1+T2` appears with combined capacity.
   - On separation (`S14`), **`TABLE_SEPARATED`** restores independent tables `T1` and `T2` cleanly.
3. *(Optional Live Floor Plan Integration)*: Under **`Camera Management`**, register a `video_file` camera pointing to a clip under `data/test_videos/`, assign table ROIs (`E1`, `E2`), and click **`Start CV`** to watch live `AVAILABLE -> OCCUPIED -> NEEDS_CLEANING` badges update directly on **`Live Floor Plan`**.

### Step 6 — Operations, Waitlist Conflict Guard, Reservations & POS Checkout Workflows
1. **Waitlist Conflict & Seating (`Waiting List`):**
   - Add a guest (e.g., `"Ananya Rao"`, party of `2`, phone `+91 98450-11223`).
   - Verify only **`AVAILABLE`** tables appear in the assignment dropdown (trying to API-seat onto an `OCCUPIED`/`RESERVED` table is rejected with `409 Conflict`).
   - Select an available table (e.g., `T2`) and click **`Seat`**. `T2` immediately turns Red (**`OCCUPIED`**) on the Floor Plan.
2. **POS Multi-Item Billing & Returning Customer Lookup (`Live Floor Plan` Drawer):**
   - Click occupied table `T2` -> expand **Close / Record Bill (POS Ready)** inside the Table Detail Drawer.
   - Add menu items (e.g., `Butter Chicken`, `Garlic Naan`), apply an optional discount (`<= gross`), verify automatic `5%` GST calculation, enter returning phone `+91 98450-11223`, check **Customer consent granted** (`Opt-In`), select **`Mark table Needs Cleaning after payment`**, and submit.
   - **Expected Output:** Bill closes cleanly (`Net ₹` with exact integer-paise math), `T2` switches to Amber (**`NEEDS_CLEANING`**), and returning visits/loyalty tier increment when switching **`Intelligence`** dataset filter to `Genuine Transactions`.
   - Re-open `T2` drawer and click **`Mark Available`** -> `T2` turns Emerald (**`AVAILABLE`**) and triggers a ready-to-seat notification if matching waitlist guests are waiting.
3. **Reservations & Operational Analytics:**
   - Open **`Reservations`**, create a reservation assigned to an `AVAILABLE` table -> table turns Blue (**`RESERVED`**); test **`Seat`** (`OCCUPIED`) and **`Complete`** (`COMPLETED`).
   - Open **`Analytics`** to view DB-computed `Overall Occupancy %`, `Avg Occupancy Duration`, `Avg Wait Time`, peak dining hours (`BarChart`), and table utilization breakdown.

---

## 3. Clean Teardown After Demo

1. Under **`Intelligence -> Demo Dataset`**, check `Confirm reset simulated data only` and click **`Reset Demo Data`** to wipe synthetic `is_demo = 1` intelligence rows without affecting any genuine transactions.
2. Press **`Ctrl+C`** in the terminal running `./start_local.sh` to stop both Uvicorn and Vite cleanly.
