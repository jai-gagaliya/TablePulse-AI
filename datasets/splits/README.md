# Dataset Splits

Split manifests for future manually annotated real-world datasets should enforce **strict venue-disjoint splitting**:

- Never share frames from the same restaurant camera viewpoint across `train`, `val`, and `test`.
- Store only text/JSON frame-index and video-ID split lists here (`*.json`, `*.csv`); keep all raw video media inside gitignored `datasets/raw/` or `data/test_videos/`.
