import { useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Clock, Radio, Sparkles, VideoOff } from 'lucide-react';
import type { CameraStatus, StatusSource, SystemMode, TableStatus } from '../types';

export function TableStatusBadge({ status }: { status: TableStatus }) {
  switch (status) {
    case 'AVAILABLE':
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-inset ring-emerald-600/20">
          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
          Available
        </span>
      );
    case 'OCCUPIED':
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-medium text-rose-700 ring-1 ring-inset ring-rose-600/20">
          <Activity className="h-3.5 w-3.5" aria-hidden="true" />
          Occupied
        </span>
      );
    case 'NEEDS_CLEANING':
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-600/20">
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          Needs Cleaning
        </span>
      );
    case 'RESERVED':
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-0.5 text-xs font-medium text-blue-700 ring-1 ring-inset ring-blue-600/20">
          <Clock className="h-3.5 w-3.5" aria-hidden="true" />
          Reserved
        </span>
      );
  }
}

export function SourceTag({ source }: { source: StatusSource }) {
  if (source === 'AI_CV') {
    return (
      <span className="inline-flex items-center rounded bg-slate-900 px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-white">
        AI CV
      </span>
    );
  }
  if (source === 'DEMO_SIM') {
    return (
      <span className="inline-flex items-center rounded bg-violet-100 px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-violet-700">
        DEMO
      </span>
    );
  }
  if (source === 'MANUAL') {
    return (
      <span className="inline-flex items-center rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
        MANUAL
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
      SYSTEM
    </span>
  );
}

export function SystemModeBadge({ mode }: { mode: SystemMode }) {
  if (mode === 'LIVE_CAMERA') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 sm:px-3 py-1 text-[11px] sm:text-xs font-semibold text-emerald-700 ring-1 ring-emerald-600/25 whitespace-nowrap">
        <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
        <span className="sm:hidden">LIVE CV</span>
        <span className="hidden sm:inline">LIVE CAMERA MODE</span>
      </span>
    );
  }
  if (mode === 'DEMO') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-violet-50 px-2.5 sm:px-3 py-1 text-[11px] sm:text-xs font-semibold text-violet-700 ring-1 ring-violet-600/25 whitespace-nowrap">
        <Radio className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span className="sm:hidden">DEMO MODE</span>
        <span className="hidden sm:inline">DEMO MODE (SIMULATED)</span>
      </span>
    );
  }
  if (mode === 'DEGRADED') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 sm:px-3 py-1 text-[11px] sm:text-xs font-semibold text-rose-700 ring-1 ring-rose-600/25 whitespace-nowrap">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span className="sm:hidden">CAM ISSUE</span>
        <span className="hidden sm:inline">CAMERA CONNECTION ISSUE</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 sm:px-3 py-1 text-[11px] sm:text-xs font-medium text-slate-600 ring-1 ring-slate-300 whitespace-nowrap">
      <VideoOff className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span className="sm:hidden">STANDBY</span>
      <span className="hidden sm:inline">STANDBY — NO LIVE CAMERAS</span>
    </span>
  );
}

export function CameraStatusBadge({ status }: { status: CameraStatus }) {
  const styles: Record<CameraStatus, string> = {
    CONNECTED: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
    CONNECTING: 'bg-blue-50 text-blue-700 ring-blue-600/20',
    DISCONNECTED: 'bg-rose-50 text-rose-700 ring-rose-600/20',
    ERROR: 'bg-rose-50 text-rose-700 ring-rose-600/20',
    DEMO: 'bg-violet-50 text-violet-700 ring-violet-600/20',
  };
  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${styles[status]}`}>
      {status === 'DEMO' ? 'DEMO (SIMULATED)' : status}
    </span>
  );
}

export function LiveOccupancyDuration({ occupiedSince, active }: { occupiedSince: string | null; active: boolean }) {
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    if (!active || !occupiedSince) return;
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [active, occupiedSince]);

  if (!active || !occupiedSince) return <span>—</span>;
  const startMs = Date.parse(occupiedSince);
  if (Number.isNaN(startMs)) return <span>—</span>;
  const totalSec = Math.max(0, Math.floor((nowMs - startMs) / 1000));
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  if (hrs > 0) return <span>{hrs}h {mins}m</span>;
  if (mins > 0) return <span>{mins}m {secs.toString().padStart(2, '0')}s</span>;
  return <span>{secs}s</span>;
}
