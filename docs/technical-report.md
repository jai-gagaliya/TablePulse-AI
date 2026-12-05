# Technical Report Outline: TablePulse AI

> **Document Status:** Structural outline for the eventual academic/engineering technical report. Experimental result subsections should remain unpopulated until real-world benchmark evaluation (`docs/experiments.md`, `docs/model-benchmarks.md`) is completed.

---

## Abstract *(Draft Outline)*
- Brief problem framing: dynamic dining-room seating topologies vs static camera ROI assumptions in restaurant occupancy systems.
- System contribution: coupling zero-biometric person detection, instance-segmented tabletop tracking, temporal layout-change reasoning, and real-time WebSocket operational tooling.
- Scope note clearly distinguishing implemented engineering capabilities and deterministic regression verification from future real-world multi-venue benchmarking.

## 1. Introduction & Motivation
- 1.1 Operational Challenges in High-Turnover & Flexible-Seating Restaurants
- 1.2 Limitations of Static Calibration & Frame-by-Frame Occupancy Classifiers
- 1.3 Privacy-Preserving Design Goals (Class-0 Only Detection, Ephemeral Frames, Consent Accounting)

## 2. Related Work *(To Be Populated with Verified Citations)*
- 2.1 Vision-Based Crowd & Seat Occupancy Monitoring
- 2.2 Multi-Object Tracking & Data Association (Bipartite / Hungarian Assignment)
- 2.3 Spatial Layout Understanding & Human-Object Interaction

## 3. System Architecture
- 3.1 Full-Stack Modular Design (`cv_engine`, `backend/app`, `frontend`)
- 3.2 Real-Time Concurrency Model (`CVRunnerService`, `StateManager`, `WebSocketManager`)
- 3.3 Persistence, Security Boundaries & Privacy Controls

## 4. Computer Vision & Autonomous Layout Methodology
- 4.1 Person & Tabletop Detection (`YOLOPersonDetector`, `TableDetector`)
- 4.2 Persistent Physical Table Tracking & Composite Surface Preservation (`TableTracker`)
- 4.3 Person-to-Polygon Association & Posture-Aware Waiter Filtering (`geometry.py`)
- 4.4 Temporal Occupancy Debouncing FSM (`TemporalOccupancyTracker`)
- 4.5 Autonomous Join/Separation Hysteresis & Multi-Camera Coordination (`LayoutStateEngine`, `MultiCameraLayoutCoordinator`)

## 5. Evaluation Methodology
- 5.1 Synthetic & Deterministic End-to-End Test Suite (`cv_engine/tests/`, `backend/tests/`)
- 5.2 Dataset Design, Licensing & Venue-Disjoint Splits (`docs/dataset.md`)
- 5.3 Evaluation Metrics (Occupancy Macro-F1, Join/Split Event Latency & Precision/Recall, ID Continuity)

## 6. Results & Analysis *(Pending Annotated Benchmark Execution)*
- 6.1 YOLOv8n vs YOLOv8s vs YOLOv8m Latency & Occupancy Accuracy
- 6.2 Autonomous Join/Separation Confusion Analysis
- 6.3 Sensitivity & Ablation Studies (Posture Filter, Grace Window, Contour Fallback)

## 7. Security, Privacy & Threat Model Summary
- 7.1 Authentication, RBAC & Multi-Tenant Isolation
- 7.2 Camera SSRF Threat Model & Encrypted Backup Verification
- 7.3 Known Architectural Limitations for Public SaaS Deployment

## 8. Limitations & Future Research
- 8.1 Perspective Foreshortening & Monocular Calibration Limits
- 8.2 Domain Shift on Pretrained COCO Tabletop Weights
- 8.3 Future Directions (Homography Estimation, Fine-Tuned Seg/OBB Models, Multi-Camera Fusion)

## 9. Conclusion
- Summary of implemented engineering foundation and next empirical research milestones.
