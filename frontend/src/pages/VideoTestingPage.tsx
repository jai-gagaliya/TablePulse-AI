import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Film, Layers, Play, Plus, Square, Trash2, Upload } from 'lucide-react';
import { api } from '../api/client';
import { FloorPlanCanvas } from '../components/FloorPlanCanvas';
import { TableStatusBadge } from '../components/StatusBadges';
import { useApp } from '../context/AppContext';
import type { TestVideoItem, VideoTestRegion } from '../types';

export function VideoTestingPage() {
  const { videoTestSession, setVideoTestSession } = useApp();
  const [videos, setVideos] = useState<TestVideoItem[]>([]);
  const [selectedVideo, setSelectedVideo] = useState<TestVideoItem | null>(null);
  const [frameIndex, setFrameIndex] = useState(0);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [originalSessionUrl, setOriginalSessionUrl] = useState<string | null>(null);
  const [annotatedUrl, setAnnotatedUrl] = useState<string | null>(null);

  const [regions, setRegions] = useState<VideoTestRegion[]>([]);
  const [nextTableLabel, setNextTableLabel] = useState('T1');
  const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null);
  const [draftRect, setDraftRect] = useState<{ x1: number; y1: number; x2: number; y2: number } | null>(null);

  const [modelName, setModelName] = useState('yolov8s.pt');
  const [confidence, setConfidence] = useState(0.4);
  const [sensitivity, setSensitivity] = useState('balanced');
  const [occupySec, setOccupySec] = useState(2.0);
  const [vacateSec, setVacateSec] = useState(4.0);
  const [autonomousLayout, setAutonomousLayout] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const boxRef = useRef<HTMLDivElement | null>(null);

  const loadVideos = useCallback(async () => {
    const list = await api.listTestVideos();
    setVideos(list);
    if (list.length > 0 && !selectedVideo) {
      setSelectedVideo(list[0]);
      setRegions(list[0].regions || []);
    }
  }, [selectedVideo]);

  useEffect(() => {
    loadVideos().catch(() => {});
  }, [loadVideos]);

  // Load preview frame whenever selectedVideo or frameIndex changes
  useEffect(() => {
    if (!selectedVideo) return;
    let cancelled = false;
    api
      .fetchTestVideoFrameBlobUrl(selectedVideo.id, frameIndex)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        setPreviewUrl((old) => {
          if (old) URL.revokeObjectURL(old);
          return url;
        });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selectedVideo, frameIndex]);

  // Refresh annotated & synchronized original frame while a session is active or completed
  useEffect(() => {
    if (!videoTestSession || videoTestSession.frames_processed === 0) return;
    let cancelled = false;
    api
      .fetchAnnotatedFrameBlobUrl(videoTestSession.session_id)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        setAnnotatedUrl((old) => {
          if (old) URL.revokeObjectURL(old);
          return url;
        });
      })
      .catch(() => {});
    if (videoTestSession.autonomous_layout) {
      api
        .fetchOriginalSessionFrameBlobUrl(videoTestSession.session_id)
        .then((url) => {
          if (cancelled) {
            URL.revokeObjectURL(url);
            return;
          }
          setOriginalSessionUrl((old) => {
            if (old) URL.revokeObjectURL(old);
            return url;
          });
        })
        .catch(() => {});
    }
    return () => {
      cancelled = true;
    };
  }, [videoTestSession?.session_id, videoTestSession?.frames_processed, videoTestSession?.autonomous_layout]);

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const created = await api.uploadTestVideo(file);
      const list = await api.listTestVideos();
      setVideos(list);
      setSelectedVideo(created);
      setRegions([]);
      setFrameIndex(0);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setBusy(false);
      e.target.value = '';
    }
  };

  const handleDeleteVideo = async (vid: TestVideoItem) => {
    setError(null);
    try {
      await api.deleteTestVideo(vid.id);
      const list = await api.listTestVideos();
      setVideos(list);
      if (selectedVideo?.id === vid.id) {
        setSelectedVideo(list[0] ?? null);
        setRegions(list[0]?.regions || []);
        setVideoTestSession(null);
        setAnnotatedUrl((old) => {
          if (old) URL.revokeObjectURL(old);
          return null;
        });
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Unable to delete video');
    }
  };

  const getRelPoint = (e: React.MouseEvent<HTMLDivElement>) => {
    const el = boxRef.current;
    if (!el) return { x: 0, y: 0 };
    const r = el.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)),
      y: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)),
    };
  };

  const commitDraftRegion = async () => {
    if (!selectedVideo || !draftRect) return;
    const x1 = Math.min(draftRect.x1, draftRect.x2);
    const x2 = Math.max(draftRect.x1, draftRect.x2);
    const y1 = Math.min(draftRect.y1, draftRect.y2);
    const y2 = Math.max(draftRect.y1, draftRect.y2);
    if (x2 - x1 < 0.03 || y2 - y1 < 0.03) return;

    const label = nextTableLabel.trim() || `T${regions.length + 1}`;
    const newReg: VideoTestRegion = {
      table_id: `vt_${Date.now()}_${regions.length + 1}`,
      table_number: label,
      polygon: [
        { x: Number(x1.toFixed(4)), y: Number(y1.toFixed(4)) },
        { x: Number(x2.toFixed(4)), y: Number(y1.toFixed(4)) },
        { x: Number(x2.toFixed(4)), y: Number(y2.toFixed(4)) },
        { x: Number(x1.toFixed(4)), y: Number(y2.toFixed(4)) },
      ],
    };
    const updated = [...regions, newReg];
    setRegions(updated);
    setDraftRect(null);
    setNextTableLabel(`T${updated.length + 1}`);
    await api.saveTestVideoRegions(selectedVideo.id, updated);
  };

  const handleStartDetection = async () => {
    if (!selectedVideo) return;
    setBusy(true);
    setError(null);
    try {
      const snap = await api.startVideoTestSession({
        video_id: selectedVideo.id,
        regions,
        model_name: modelName,
        confidence_threshold: confidence,
        occupy_confirm_seconds: occupySec,
        vacate_confirm_seconds: vacateSec,
        grace_period_seconds: 2.0,
        sensitivity,
        playback_speed: 1.0,
        autonomous_layout: autonomousLayout,
        enable_contour_supplement: autonomousLayout,
      });
      setVideoTestSession(snap);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Unable to start video test');
    } finally {
      setBusy(false);
    }
  };

  const handleStopDetection = async () => {
    if (!videoTestSession) return;
    setError(null);
    try {
      const snap = await api.stopVideoTestSession(videoTestSession.session_id);
      setVideoTestSession(snap);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Unable to stop video test session');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">
            External Video Testing Sandbox
          </h1>
          <p className="text-xs text-slate-500">
            Upload restaurant test footage (MP4, AVI, MOV, MKV, WebM), draw table ROIs, and validate the live YOLO + OpenCV occupancy pipeline separately from CCTV streams.
          </p>
        </div>

        <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800">
          <Upload className="h-4 w-4" />
          Upload Test Video
          <input
            type="file"
            accept=".mp4,.avi,.mov,.mkv,.webm,video/*"
            onChange={handleUpload}
            className="sr-only"
          />
        </label>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          {error}
        </div>
      )}

      {/* Uploaded Video Selector */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {videos.length === 0 ? (
          <div className="col-span-full rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-xs text-slate-500">
            No test videos loaded. Upload an MP4, AVI, MOV, or MKV file above to begin validation.
          </div>
        ) : (
          videos.map((v) => {
            const active = selectedVideo?.id === v.id;
            return (
              <div
                key={v.id}
                onClick={() => {
                  setSelectedVideo(v);
                  setRegions(v.regions || []);
                  setFrameIndex(0);
                  setAnnotatedUrl((old) => {
                    if (old) URL.revokeObjectURL(old);
                    return null;
                  });
                  setOriginalSessionUrl((old) => {
                    if (old) URL.revokeObjectURL(old);
                    return null;
                  });
                }}
                className={`cursor-pointer rounded-xl border p-4 transition ${
                  active ? 'border-slate-900 bg-white ring-1 ring-slate-900' : 'border-slate-200 bg-white hover:border-slate-300'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <Film className="h-4 w-4 shrink-0 text-slate-500" />
                    <span className="truncate text-xs font-semibold text-slate-900">{v.filename}</span>
                  </div>
                  {!v.is_shared && (
                    <button
                      type="button"
                      aria-label={`Delete ${v.filename}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDeleteVideo(v);
                      }}
                      className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
                <div className="mt-2 text-[11px] text-slate-500">
                  {v.width}×{v.height} • {v.fps} FPS • {v.duration_seconds}s • {(v.size_bytes / (1024 * 1024)).toFixed(2)} MB
                </div>
              </div>
            );
          })
        )}
      </div>

      {selectedVideo && (
        <div className="grid grid-cols-1 gap-5 sm:gap-6 min-[1340px]:grid-cols-12">
          {/* ROI Drawing + Annotated Video Preview */}
          <section className="min-w-0 min-[1340px]:col-span-8 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <h2 className="text-sm font-semibold text-slate-900">
                  {videoTestSession?.running || annotatedUrl ? 'Annotated YOLO Detection & Table Regions' : 'Define Table Regions on Video Frame'}
                </h2>
                <p className="text-xs text-slate-500">
                  Enter a table label and drag a rectangle over the table + chairs, then click Add Region.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  aria-label="Next table region label"
                  value={nextTableLabel}
                  onChange={(e) => setNextTableLabel(e.target.value)}
                  className="w-20 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-semibold"
                />
                {draftRect && (
                  <button
                    type="button"
                    onClick={commitDraftRegion}
                    className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Add Region
                  </button>
                )}
                {regions.length > 0 && (
                  <button
                    type="button"
                    onClick={async () => {
                      setRegions([]);
                      setNextTableLabel('T1');
                      await api.saveTestVideoRegions(selectedVideo.id, []);
                    }}
                    className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-600 hover:bg-slate-50"
                  >
                    Clear Regions ({regions.length})
                  </button>
                )}
              </div>
            </div>

            {/* Frame scrubber */}
            {!videoTestSession?.running && selectedVideo.frame_count > 1 && (
              <div className="flex items-center gap-3 text-xs text-slate-600">
                <label htmlFor="frame-scrub">Preview Frame:</label>
                <input
                  id="frame-scrub"
                  type="range"
                  min={0}
                  max={Math.max(0, selectedVideo.frame_count - 1)}
                  value={frameIndex}
                  onChange={(e) => {
                    setAnnotatedUrl(null);
                    setFrameIndex(Number(e.target.value));
                  }}
                  className="flex-1"
                />
                <span className="font-mono">{frameIndex} / {selectedVideo.frame_count}</span>
              </div>
            )}

            <div
              ref={boxRef}
              onMouseDown={(e) => {
                const p = getRelPoint(e);
                setDragStart(p);
                setDraftRect({ x1: p.x, y1: p.y, x2: p.x, y2: p.y });
              }}
              onMouseMove={(e) => {
                if (!dragStart) return;
                const p = getRelPoint(e);
                setDraftRect({ x1: dragStart.x, y1: dragStart.y, x2: p.x, y2: p.y });
              }}
              onMouseUp={() => setDragStart(null)}
              className="relative aspect-video w-full cursor-crosshair select-none overflow-hidden rounded-xl border border-slate-300 bg-slate-900"
            >
              {(annotatedUrl || previewUrl) ? (
                videoTestSession?.autonomous_layout && annotatedUrl && originalSessionUrl ? (
                  <div className="grid h-full w-full grid-cols-1 gap-1 sm:grid-cols-2">
                    <div className="relative h-full w-full overflow-hidden">
                      <img
                        src={originalSessionUrl}
                        alt="Original synchronized frame"
                        className="h-full w-full object-contain pointer-events-none"
                      />
                      <span className="absolute left-2 top-2 rounded bg-slate-900/80 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                        Original Video
                      </span>
                    </div>
                    <div className="relative h-full w-full overflow-hidden">
                      <img
                        src={annotatedUrl}
                        alt="Annotated CV overlay frame"
                        className="h-full w-full object-contain pointer-events-none"
                      />
                      <span className="absolute left-2 top-2 rounded bg-indigo-700/85 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                        CV Overlay
                      </span>
                    </div>
                  </div>
                ) : (
                  <img
                    src={annotatedUrl || previewUrl || ''}
                    alt="Video test frame"
                    className="h-full w-full object-contain pointer-events-none"
                  />
                )
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-slate-400">
                  Loading frame...
                </div>
              )}

              {!annotatedUrl && (
                <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="pointer-events-none absolute inset-0 h-full w-full">
                  {regions.map((r) => (
                    <g key={r.table_id}>
                      <polygon
                        points={r.polygon.map((pt) => `${pt.x * 100},${pt.y * 100}`).join(' ')}
                        fill="rgba(37, 99, 235, 0.20)"
                        stroke="#2563eb"
                        strokeWidth="0.6"
                      />
                    </g>
                  ))}
                  {draftRect && (
                    <rect
                      x={Math.min(draftRect.x1, draftRect.x2) * 100}
                      y={Math.min(draftRect.y1, draftRect.y2) * 100}
                      width={Math.abs(draftRect.x2 - draftRect.x1) * 100}
                      height={Math.abs(draftRect.y2 - draftRect.y1) * 100}
                      fill="rgba(245, 158, 11, 0.25)"
                      stroke="#f59e0b"
                      strokeWidth="0.7"
                      strokeDasharray="2 1"
                    />
                  )}
                </svg>
              )}
            </div>

            {/* Mode + Detection Controls */}
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
              <label className="inline-flex items-center gap-2 font-medium text-slate-800 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autonomousLayout}
                  onChange={(e) => setAutonomousLayout(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 accent-indigo-600"
                />
                <Layers className="h-3.5 w-3.5 text-indigo-600" />
                Autonomous Table Detection, Tracking &amp; Join/Split Layout (Phase 4.2)
              </label>
              <span className="text-[11px] text-slate-500">
                {autonomousLayout ? 'No manual regions required' : 'Uses manually drawn table regions'}
              </span>
            </div>

            {/* Detection Controls */}
            <div className="grid grid-cols-1 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5 sm:p-4 min-[420px]:grid-cols-2 sm:grid-cols-3 lg:grid-cols-5">
              <div>
                <label className="block text-[11px] font-medium text-slate-600">YOLO Model</label>
                <select
                  value={modelName}
                  onChange={(e) => setModelName(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                >
                  <option value="yolov8n.pt">yolov8n.pt (Fast)</option>
                  <option value="yolov8s.pt">yolov8s.pt (Balanced)</option>
                  <option value="yolov8m.pt">yolov8m.pt (High Acc)</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-600">Confidence</label>
                <input
                  type="number"
                  min={0.15}
                  max={0.9}
                  step={0.05}
                  value={confidence}
                  onChange={(e) => setConfidence(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-600">Sensitivity</label>
                <select
                  value={sensitivity}
                  onChange={(e) => setSensitivity(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                >
                  <option value="strict">Strict</option>
                  <option value="balanced">Balanced</option>
                  <option value="high">High</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-600">Occupy / Vacate (s)</label>
                <div className="mt-1 flex gap-1">
                  <input
                    type="number"
                    min={0.5}
                    max={20}
                    step={0.5}
                    value={occupySec}
                    onChange={(e) => setOccupySec(Number(e.target.value))}
                    className="w-1/2 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                  />
                  <input
                    type="number"
                    min={0.5}
                    max={30}
                    step={0.5}
                    value={vacateSec}
                    onChange={(e) => setVacateSec(Number(e.target.value))}
                    className="w-1/2 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                  />
                </div>
              </div>
              <div className="flex items-end min-[420px]:col-span-2 sm:col-span-3 lg:col-span-1">
                {videoTestSession?.running ? (
                  <button
                    type="button"
                    onClick={handleStopDetection}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-rose-600 px-3 py-2 text-xs font-semibold text-white hover:bg-rose-700"
                  >
                    <Square className="h-3.5 w-3.5" />
                    Stop
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={busy || (!autonomousLayout && regions.length === 0)}
                    onClick={handleStartDetection}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
                  >
                    <Play className="h-3.5 w-3.5" />
                    Start Detection
                  </button>
                )}
              </div>
            </div>
          </section>

          {/* Live Status Cards & Occupancy Timeline */}
          <section className="min-w-0 min-[1340px]:col-span-4 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-4">
            <div>
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-900">Live Table States & Timeline</h2>
                {videoTestSession && (
                  <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                    {videoTestSession.testing_label}
                  </span>
                )}
              </div>
              {videoTestSession && (
                <div className="mt-2 grid grid-cols-2 sm:grid-cols-4 gap-2 rounded-lg bg-slate-50 p-2.5 text-[11px]">
                  <div>
                    <div className="text-slate-400">FPS / Latency</div>
                    <div className="font-semibold text-slate-900">
                      {videoTestSession.processing_fps} FPS / {videoTestSession.avg_latency_ms}ms
                    </div>
                  </div>
                  <div>
                    <div className="text-slate-400">People (Last/Peak)</div>
                    <div className="font-semibold text-slate-900">
                      {videoTestSession.detected_people_last} / {videoTestSession.detected_people_peak}
                    </div>
                  </div>
                  <div>
                    <div className="text-slate-400">Avg Confidence</div>
                    <div className="font-semibold text-slate-900">{videoTestSession.avg_confidence}</div>
                  </div>
                  {videoTestSession.autonomous_layout && (
                    <div>
                      <div className="text-slate-400">Join Conf</div>
                      <div className="font-semibold text-indigo-700">{videoTestSession.join_confidence ?? 0}</div>
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="space-y-2">
              {videoTestSession ? (
                videoTestSession.tables.map((t) => (
                  <div
                    key={t.table_id}
                    className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs"
                  >
                    <div>
                      <div className="font-semibold text-slate-900">{t.table_number}</div>
                      <div className="text-[10px] text-slate-500">
                        {t.people_count} guest(s) • {t.reason}
                      </div>
                    </div>
                    <TableStatusBadge status={t.status} />
                  </div>
                ))
              ) : (
                <p className="text-xs text-slate-500">
                  {autonomousLayout
                    ? 'Autonomous layout mode active. Click Start Detection to detect, track, join & split tables automatically.'
                    : `${regions.length} table region(s) defined. Click Start Detection to observe live table transitions.`}
                </p>
              )}
            </div>

            {videoTestSession?.autonomous_layout && videoTestSession.logical_tables && videoTestSession.logical_tables.length > 0 && (
              <div className="border-t border-slate-100 pt-3 space-y-2">
                <h3 className="text-xs font-semibold text-slate-700">Live Synchronized Floor Plan</h3>
                <FloorPlanCanvas
                  tables={videoTestSession.logical_tables}
                  zones={['Video Test']}
                  selectedTableId={null}
                  onSelectTable={() => {}}
                />
              </div>
            )}

            <div className="border-t border-slate-100 pt-3">
              <h3 className="text-xs font-semibold text-slate-700">Occupancy Transition Timeline</h3>
              <div className="mt-2 max-h-60 space-y-1.5 overflow-y-auto">
                {!videoTestSession || videoTestSession.timeline.length === 0 ? (
                  <p className="text-xs text-slate-400">No table transitions recorded yet.</p>
                ) : (
                  videoTestSession.timeline.map((ev, idx) => (
                    <div key={idx} className="rounded-lg bg-slate-50 px-3 py-2 text-[11px]">
                      <div className="flex items-center justify-between font-semibold text-slate-800">
                        <span>
                          {ev.table_number}: {ev.from_status} → {ev.to_status}
                        </span>
                        <span className="font-mono text-slate-500">{ev.video_time_seconds}s</span>
                      </div>
                      <div className="text-slate-500">
                        {ev.people_count} guest(s) • conf {ev.confidence} • {ev.reason}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
