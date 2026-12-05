import React, { useEffect, useRef, useState } from 'react';
import { Camera, Check, Play, Plus, RefreshCw, Square, Trash2, Wifi } from 'lucide-react';
import { api } from '../api/client';
import { CameraStatusBadge } from '../components/StatusBadges';
import { useApp } from '../context/AppContext';
import type { CameraConnectivityResult, CameraInfo, CameraSourceType, TableRegionPoint } from '../types';

export function CameraManagementPage() {
  const { cameras, tables, settings, cvOverlayBoxes, refreshCameras, refreshAll } = useApp();
  const [name, setName] = useState('');
  const [zone, setZone] = useState(settings?.zones?.[0] || 'Main Dining');
  const [sourceType, setSourceType] = useState<CameraSourceType>('rtsp');
  const [streamUrl, setStreamUrl] = useState('');
  const [fpsTarget, setFpsTarget] = useState(4);
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [probeResults, setProbeResults] = useState<Record<string, CameraConnectivityResult>>({});

  // Visual ROI Editor State
  const [roiCam, setRoiCam] = useState<CameraInfo | null>(null);
  const [snapshotUrl, setSnapshotUrl] = useState<string | null>(null);
  const [snapLoading, setSnapLoading] = useState(false);
  const [selectedTableId, setSelectedTableId] = useState<string>('');
  const [draftRect, setDraftRect] = useState<{ x1: number; y1: number; x2: number; y2: number } | null>(null);
  const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null);
  const canvasBoxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    return () => {
      if (snapshotUrl) URL.revokeObjectURL(snapshotUrl);
    };
  }, [snapshotUrl]);

  const handleAddCamera = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setMessage(null);
    try {
      await api.createCamera({
        name: name.trim(),
        zone,
        source_type: sourceType,
        stream_url: streamUrl.trim(),
        fps_target: fpsTarget,
      });
      setName('');
      setStreamUrl('');
      await refreshCameras();
      setMessage({ kind: 'ok', text: 'Camera added and stream credentials encrypted.' });
    } catch (err: unknown) {
      setMessage({ kind: 'err', text: err instanceof Error ? err.message : 'Failed to add camera' });
    } finally {
      setSubmitting(false);
    }
  };

  const handleTest = async (camId: string) => {
    setMessage(null);
    try {
      const res = await api.testCamera(camId);
      setProbeResults((prev) => ({ ...prev, [camId]: res }));
      await refreshCameras();
    } catch (err: unknown) {
      setMessage({ kind: 'err', text: err instanceof Error ? err.message : 'Test failed' });
    }
  };

  const handleToggleCV = async (cam: CameraInfo) => {
    setMessage(null);
    try {
      if (cam.cv_running) await api.stopCameraCV(cam.id);
      else await api.startCameraCV(cam.id);
      await refreshCameras();
    } catch (err: unknown) {
      setMessage({ kind: 'err', text: err instanceof Error ? err.message : 'CV toggle failed' });
    }
  };

  const handleDelete = async (camId: string) => {
    setMessage(null);
    try {
      await api.deleteCamera(camId);
      if (roiCam?.id === camId) setRoiCam(null);
      await refreshAll();
    } catch (err: unknown) {
      setMessage({ kind: 'err', text: err instanceof Error ? err.message : 'Failed to delete camera' });
    }
  };

  const loadSnapshotForEditor = async (cam: CameraInfo) => {
    setRoiCam(cam);
    setSnapLoading(true);
    setMessage(null);
    const camTables = tables.filter((t) => t.camera_id === cam.id);
    if (camTables.length > 0) {
      if (!camTables.some((t) => t.id === selectedTableId)) {
        setSelectedTableId(camTables[0].id);
      }
    } else if (tables.length > 0 && !selectedTableId) {
      setSelectedTableId(tables[0].id);
    }
    try {
      const url = await api.fetchCameraSnapshotBlobUrl(cam.id);
      setSnapshotUrl((old) => {
        if (old) URL.revokeObjectURL(old);
        return url;
      });
    } catch (err: unknown) {
      setSnapshotUrl((old) => {
        if (old) URL.revokeObjectURL(old);
        return null;
      });
      setMessage({ kind: 'err', text: err instanceof Error ? err.message : 'Could not capture frame' });
    } finally {
      setSnapLoading(false);
    }
  };

  const getRelPoint = (e: React.MouseEvent<HTMLDivElement>) => {
    const el = canvasBoxRef.current;
    if (!el) return { x: 0, y: 0 };
    const r = el.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)),
      y: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)),
    };
  };

  const handleSaveRegion = async () => {
    if (!roiCam || !selectedTableId || !draftRect) return;
    const xMin = Math.min(draftRect.x1, draftRect.x2);
    const xMax = Math.max(draftRect.x1, draftRect.x2);
    const yMin = Math.min(draftRect.y1, draftRect.y2);
    const yMax = Math.max(draftRect.y1, draftRect.y2);
    if (xMax - xMin < 0.02 || yMax - yMin < 0.02) {
      setMessage({ kind: 'err', text: 'Draw a larger region box over the table.' });
      return;
    }
    const region: TableRegionPoint[] = [
      { x: Number(xMin.toFixed(4)), y: Number(yMin.toFixed(4)) },
      { x: Number(xMax.toFixed(4)), y: Number(yMin.toFixed(4)) },
      { x: Number(xMax.toFixed(4)), y: Number(yMax.toFixed(4)) },
      { x: Number(xMin.toFixed(4)), y: Number(yMax.toFixed(4)) },
    ];
    try {
      await api.updateTable(selectedTableId, { camera_id: roiCam.id, occupancy_region: region });
      setDraftRect(null);
      await refreshAll();
      setMessage({ kind: 'ok', text: 'Table occupancy region saved and synced to CV engine.' });
    } catch (err: unknown) {
      setMessage({ kind: 'err', text: err instanceof Error ? err.message : 'Unable to save occupancy region' });
    }
  };

  const overlayPeople = roiCam ? cvOverlayBoxes[roiCam.id] || [] : [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">Camera Management & Table Regions</h1>
        <p className="text-xs text-slate-500">
          Connect RTSP CCTV feeds or local dining-room video files, test streams, and define table ROI regions for YOLO detection. Stream credentials are encrypted at rest and never exposed.
        </p>
      </div>

      {message && (
        <div
          role="status"
          className={`rounded-lg border px-4 py-2.5 text-xs ${
            message.kind === 'ok'
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
              : 'border-rose-200 bg-rose-50 text-rose-700'
          }`}
        >
          {message.text}
        </div>
      )}

      {/* Add Camera Form */}
      <form onSubmit={handleAddCamera} className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <h2 className="text-sm font-semibold text-slate-900">Connect New Camera Feed</h2>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5">
          <div>
            <label htmlFor="cam-name" className="block text-xs font-medium text-slate-700">Camera Name</label>
            <input
              id="cam-name"
              type="text"
              required
              placeholder="e.g., Main Dining Ceiling"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="cam-zone" className="block text-xs font-medium text-slate-700">Zone</label>
            <select
              id="cam-zone"
              value={zone}
              onChange={(e) => setZone(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              {(settings?.zones || ['Main Dining', 'Window Booths', 'Patio', 'Bar Lounge']).map((z) => (
                <option key={z} value={z}>{z}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="cam-type" className="block text-xs font-medium text-slate-700">Source Type</label>
            <select
              id="cam-type"
              value={sourceType}
              onChange={(e) => setSourceType(e.target.value as CameraSourceType)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="rtsp">RTSP IP Camera / CCTV</option>
              <option value="video_file">Local Video File (.mp4/.avi)</option>
            </select>
          </div>
          <div className="lg:col-span-2">
            <label htmlFor="cam-url" className="block text-xs font-medium text-slate-700">
              {sourceType === 'rtsp' ? 'RTSP Stream URL (encrypted at rest)' : 'Absolute Video File Path'}
            </label>
            <input
              id="cam-url"
              type="text"
              required
              placeholder={
                sourceType === 'rtsp'
                  ? 'rtsp://user:pass@192.168.1.50:554/stream1'
                  : '/path/to/dining_footage.mp4'
              }
              value={streamUrl}
              onChange={(e) => setStreamUrl(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
            />
          </div>
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-xs text-slate-600">
            <label htmlFor="cam-fps">Analysis Rate (FPS):</label>
            <input
              id="cam-fps"
              type="number"
              min={0.5}
              max={15}
              step={0.5}
              value={fpsTarget}
              onChange={(e) => setFpsTarget(Number(e.target.value))}
              className="w-20 rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
            />
          </div>
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Plus className="h-4 w-4" />
            Add Camera
          </button>
        </div>
      </form>

      {/* Camera List */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {cameras.length === 0 ? (
          <div className="col-span-full rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
            No cameras configured yet. Add an RTSP IP camera or local video file above to begin live YOLO occupancy detection.
          </div>
        ) : (
          cameras.map((cam) => {
            const probe = probeResults[cam.id];
            const isDemoCam = cam.source_type === 'demo';
            return (
              <div key={cam.id} className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <Camera className="h-4 w-4 shrink-0 text-slate-500" />
                      <h3 className="truncate text-sm font-semibold text-slate-900">{cam.name}</h3>
                    </div>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {cam.zone} • {cam.assigned_table_count} table(s) assigned • {cam.fps_target} FPS
                    </p>
                  </div>
                  <CameraStatusBadge status={cam.status} />
                </div>

                <div className="mt-3 rounded-lg bg-slate-50 px-3 py-2 font-mono text-[11px] text-slate-600 truncate">
                  {cam.masked_stream_url}
                </div>

                {cam.last_error && (
                  <p className="mt-2 text-xs text-rose-600">{cam.last_error}</p>
                )}
                {probe && (
                  <p className={`mt-2 text-xs ${probe.connected ? 'text-emerald-700' : 'text-rose-600'}`}>
                    Probe: {probe.message} {probe.fps ? `• ${probe.fps} FPS` : ''}
                  </p>
                )}

                <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
                  {!isDemoCam && (
                    <>
                      <button
                        type="button"
                        onClick={() => handleTest(cam.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        <Wifi className="h-3.5 w-3.5" />
                        Test Stream
                      </button>
                      <button
                        type="button"
                        onClick={() => handleToggleCV(cam)}
                        className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-semibold ${
                          cam.cv_running
                            ? 'bg-rose-50 text-rose-700 hover:bg-rose-100'
                            : 'bg-emerald-600 text-white hover:bg-emerald-700'
                        }`}
                      >
                        {cam.cv_running ? <Square className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                        {cam.cv_running ? 'Stop YOLO CV' : 'Start YOLO CV'}
                      </button>
                      <button
                        type="button"
                        onClick={() => loadSnapshotForEditor(cam)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        Configure Regions
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    onClick={() => handleDelete(cam.id)}
                    aria-label={`Remove ${cam.name}`}
                    className="ml-auto inline-flex items-center gap-1 rounded-lg p-1.5 text-xs text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Visual Table Region (ROI) Editor */}
      {roiCam && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                Visual Table Region Editor — {roiCam.name}
              </h2>
              <p className="text-xs text-slate-500">
                Select a table, then click and drag on the camera frame below to define its occupancy detection region.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Target table for ROI"
                value={selectedTableId}
                onChange={(e) => setSelectedTableId(e.target.value)}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              >
                {tables.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.table_number} ({t.zone})
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => loadSnapshotForEditor(roiCam)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Refresh Frame
              </button>
              {draftRect && (
                <button
                  type="button"
                  onClick={handleSaveRegion}
                  className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700"
                >
                  <Check className="h-3.5 w-3.5" />
                  Save Region
                </button>
              )}
            </div>
          </div>

          <div
            ref={canvasBoxRef}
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
            className="relative mx-auto aspect-video max-w-4xl cursor-crosshair select-none overflow-hidden rounded-xl border border-slate-300 bg-slate-900"
          >
            {snapLoading ? (
              <div className="flex h-full items-center justify-center text-xs text-slate-300">
                Capturing live camera frame...
              </div>
            ) : snapshotUrl ? (
              <img src={snapshotUrl} alt={`${roiCam.name} snapshot`} className="h-full w-full object-contain pointer-events-none" />
            ) : (
              <div className="flex h-full items-center justify-center px-6 text-center text-xs text-slate-400">
                No frame available. Ensure the camera stream is reachable and click Refresh Frame.
              </div>
            )}

            {/* Existing saved ROIs + Live YOLO detections */}
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="pointer-events-none absolute inset-0 h-full w-full">
              {tables
                .filter((t) => t.camera_id === roiCam.id && t.occupancy_region && t.occupancy_region.length >= 3)
                .map((t) => (
                  <polygon
                    key={t.id}
                    points={t.occupancy_region!.map((pt) => `${pt.x * 100},${pt.y * 100}`).join(' ')}
                    fill="rgba(37, 99, 235, 0.18)"
                    stroke="#2563eb"
                    strokeWidth="0.6"
                  />
                ))}

              {overlayPeople.map((b, idx) => (
                <rect
                  key={idx}
                  x={b[0] * 100}
                  y={b[1] * 100}
                  width={(b[2] - b[0]) * 100}
                  height={(b[3] - b[1]) * 100}
                  fill="none"
                  stroke="#10b981"
                  strokeWidth="0.6"
                />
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
          </div>
        </section>
      )}
    </div>
  );
}
