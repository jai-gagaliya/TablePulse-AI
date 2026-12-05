import { useState } from 'react';
import { Play, Radio, Sparkles, Square, UserMinus, UserPlus, Wifi, WifiOff } from 'lucide-react';
import { api } from '../api/client';
import { useApp } from '../context/AppContext';

export function DemoControlBar() {
  const { overview, autoCycleRunning, refreshAll, refreshDemoStatus } = useApp();
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const isDemo = Boolean(overview?.demo_mode_active);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await fn();
      await refreshDemoStatus();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Demo action failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-xl border border-violet-200 bg-violet-50/60 p-4 space-y-3">
      {errorMsg && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {errorMsg}
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-violet-100 text-violet-700">
            <Radio className="h-4 w-4" />
          </span>
          <div>
            <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
              <h2 className="text-sm font-semibold text-slate-900">
                Demo Mode Controls
              </h2>
              <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-violet-700">
                Simulated Only — Not Real AI CV
              </span>
            </div>
            <p className="text-xs text-slate-600">
              {isDemo
                ? 'Active with sample floor plan & simulated occupancy events. Real YOLO CV runs independently on configured RTSP/video cameras.'
                : 'Enable Demo Mode to seed a 12-table sample restaurant and test occupancy, cleaning, and camera-loss workflows without live CCTV.'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!isDemo ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => run(async () => { await api.demoActivate(); await refreshAll(); })}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-violet-800 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              Activate Demo Mode
            </button>
          ) : (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => api.demoOccupy())}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <UserPlus className="h-3.5 w-3.5 text-rose-600" />
                Simulate Occupy
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => api.demoVacate())}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <UserMinus className="h-3.5 w-3.5 text-emerald-600" />
                Simulate Leave
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => api.demoNeedsCleaning())}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Sparkles className="h-3.5 w-3.5 text-amber-600" />
                Simulate Cleaning
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => api.demoCameraDisconnect())}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <WifiOff className="h-3.5 w-3.5 text-rose-600" />
                Cam Disconnect
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => api.demoCameraReconnect())}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Wifi className="h-3.5 w-3.5 text-emerald-600" />
                Cam Reconnect
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => (autoCycleRunning ? api.demoStopAuto() : api.demoStartAuto()))}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold ${
                  autoCycleRunning
                    ? 'bg-amber-100 text-amber-900 hover:bg-amber-200'
                    : 'bg-slate-900 text-white hover:bg-slate-800'
                }`}
              >
                {autoCycleRunning ? <Square className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                {autoCycleRunning ? 'Stop Auto-Cycle' : 'Auto-Cycle'}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(async () => { await api.demoDeactivate(); await refreshAll(); })}
                className="inline-flex items-center gap-1.5 rounded-lg border border-violet-300 bg-white px-3 py-1.5 text-xs font-semibold text-violet-700 hover:bg-violet-100"
              >
                Exit Demo
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
