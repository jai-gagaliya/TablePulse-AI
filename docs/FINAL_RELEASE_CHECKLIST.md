# TablePulse AI — Final GitHub Release Checklist (`Stage G`)

> **Repository:** `https://github.com/jai-gagaliya/TablePulse-AI` (`main`)
> **Audit Date:** 2026-12-05
> **Status Legend:** `Complete` | `Incomplete` | `Requires Approval`

---

## 1. Engineering, Audit & Validation Checklist

| Category | Verification Item | Status | Evidence / Notes |
| :--- | :--- | :---: | :--- |
| **Stage A Audit** | Complete read-only audit across backend, CV, frontend, setup, docs | **Complete** | Published in [`docs/final-release-audit.md`](final-release-audit.md) |
| **Stage B Fixes** | Critical live CV autonomous join/split occupancy seeding & manual table preservation (`C-01`, `C-02`) | **Complete** | Fixed in `cv_engine/pipeline.py`, `cv_runner.py`, `state_manager.py`; regression tested |
| **Stage B Fixes** | Persistent tenant ownership on uploaded test videos (`C-03`) & thread-safe session error/cleanup (`H-04`, `H-10`) | **Complete** | Fixed in `video_testing_svc.py`, `state_machine.py`, `video_test_router.py` |
| **Stage B Fixes** | Firestore `ended_at: None` session fix & email/delete null safety (`C-04`) | **Complete** | Fixed in `firestore_store.py` (basic ops; full Firestore query parity noted as out of scope) |
| **Stage B Fixes** | Production exception logging (`C-05`), SSRF IPv4-mapped IPv6 unwrap (`H-01`), per-tenant Demo isolation (`H-02`) | **Complete** | Fixed in `main.py`, `camera_security.py`, `demo_svc.py`, `demo_router.py`; regression tested |
| **Stage B Fixes** | Reservation `SEATED -> COMPLETED` (`H-03`), `StateManager`/POS concurrency locks (`H-05`), `CORE_TABLES` (`M-07`) | **Complete** | Fixed in `reservations_router.py`, `state_manager.py`, `pos_ingestion_svc.py`, `backup_svc.py` |
| **Stage B Fixes** | CV worker `cap.release()`, non-loop EOF exit, Frame-0 warmup pacing (`H-07`), Hungarian `NaN` & seed reuse (`H-08`) | **Complete** | Fixed in `cv_engine/pipeline.py`, `table_tracker.py`, `detector.py`, `geometry.py` |
| **Stage B Fixes** | Frontend >=16th table 422 fix, local reservation timezone, full logout reset, `401` eviction, error banners (`H-11`..`H-14`) | **Complete** | Fixed across `12` files under `frontend/src/`; TypeScript + Vite build clean |
| **Stage C Clean Env** | `requirements.txt` completeness, `start_local.sh` env/port ordering & portable `awk`, clean-DB boot + seed test | **Complete** | Verified isolated clean boot (`ok`, `500` demo customers, `2,111` bills, `0` FK errors) |
| **Stage D Validation** | Complete backend + CV automated pytest suite (`backend/tests/` + `cv_engine/tests/`) | **Complete** | **`71 passed, 0 failed, 0 skipped`** in `111.20s` |
| **Stage D Validation** | Frontend TypeScript & Vite production build (`frontend/dist/`) | **Complete** | `tsc -b && vite build` succeeded cleanly in `1.77s` |
| **Stage D Validation** | Live full-stack synthetic CV -> `/ws/live` -> Waitlist -> POS -> Intelligence + 4-viewport UI audit | **Complete** | `test_phase4_full_integration.py` + `test_phase5_ext_full_chain_ui.py` passed (`0` console/page/HTTP errors) |
| **Stage E Docs** | Accurate README, evaluation boundaries, privacy caveats, setup guide, `ARCHITECTURE.md` sync | **Complete** | Updated `README.md`, `LOCAL_SETUP.md`, `ARCHITECTURE.md`, `docs/PILOT_SECURITY_RUNBOOK.md`, `docs/full-system-validation-report.md` |
| **Stage F Demo** | Repeatable end-to-end demo script using only synthetic video & demo datasets | **Complete** | Published in [`docs/final-demo-guide.md`](final-demo-guide.md) |
| **Database Integrity** | Production `data/tablepulse.db*` & `data/.runtime_keys` remain `0o600`, untouched, and gitignored | **Complete** | Verified `git check-ignore` and `-rw-------` (`0o600`) on disk |
| **Markdown Links** | All relative links across `README.md` and `docs/*.md` resolve cleanly | **Complete** | Verified `0` broken links |

---

## 2. Documented Non-Blocking Scope / Future Pilot Work

| Item | Classification | Reason Deferred |
| :--- | :---: | :--- |
| Real-world annotated ground-truth CCTV benchmark (`labelled_real`) | **Incomplete (Research Scope)** | Requires physical venue camera recordings & manual frame/ID annotation; documented honestly as not evaluated |
| Live multi-camera floor-plan fusion (`coordinator.get_unified_layout()` inside `CVRunnerService`) | **Incomplete (Architectural Scope)** | Coordinator class is tested (`test_stage_e_multi_cam_layout.py`); multi-camera calibration homographies remain per-venue setup work |
| Complete `FirestoreStorage` query ordering / transactional batch parity | **Incomplete (Optional Adapter)** | SQLite WAL is the verified default; critical `open_occupancy_session` & null guards fixed cleanly without rewriting Firestore indexing |
| `HttpOnly` cookie JWT transport & multi-worker external Redis session/limiter state | **Incomplete (Production Scaling)** | Documented clearly under Current Limitations & Security Runbook for reverse-proxy single-worker pilot deployments |

---

## 3. Actions Requiring Explicit Developer Approval

| Action | Status | Details |
| :--- | :---: | :--- |
| **Stage Working Changes & Create Release Commit** | **Requires Approval** | Review modified/created files via `git status` / `git diff` before creating final commit on `main` |
| **Push Final Release Commit to GitHub (`origin/main`)** | **Requires Approval** | Held per instruction: no `git push` executed without explicit approval |
| **Tag / Publish GitHub Release (`v1.0.0` or Portfolio Release)** | **Requires Approval** | Held per instruction: publish only after reviewing proposed release summary |
