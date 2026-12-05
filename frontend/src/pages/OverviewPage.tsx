import { useState } from 'react';
import { Activity, CheckCircle2, Clock, LayoutGrid, Sparkles, Users } from 'lucide-react';
import { DemoControlBar } from '../components/DemoControlBar';
import { FloorPlanCanvas } from '../components/FloorPlanCanvas';
import { TableDetailDrawer } from '../components/TableDetailDrawer';
import { useApp } from '../context/AppContext';
import type { RestaurantTable } from '../types';

export function OverviewPage({ onGoToFloorPlan }: { onGoToFloorPlan: () => void }) {
  const { overview, tables, settings, waitlist } = useApp();
  const [selectedTable, setSelectedTable] = useState<RestaurantTable | null>(null);

  const activeSelected = selectedTable ? tables.find((t) => t.id === selectedTable.id) ?? null : null;

  const kpis = [
    {
      label: 'Total Tables',
      value: overview?.total_tables ?? tables.length,
      icon: LayoutGrid,
      accent: 'text-slate-700 bg-slate-100',
    },
    {
      label: 'Available Tables',
      value: overview?.available_tables ?? 0,
      icon: CheckCircle2,
      accent: 'text-emerald-700 bg-emerald-50',
    },
    {
      label: 'Occupied Tables',
      value: overview?.occupied_tables ?? 0,
      icon: Activity,
      accent: 'text-rose-700 bg-rose-50',
    },
    {
      label: 'Needs Cleaning',
      value: overview?.cleaning_tables ?? 0,
      icon: Sparkles,
      accent: 'text-amber-700 bg-amber-50',
    },
    {
      label: 'Customers Seated',
      value: overview?.customers_seated ?? 0,
      icon: Users,
      accent: 'text-blue-700 bg-blue-50',
    },
    {
      label: 'Customers Waiting',
      value: overview?.customers_waiting ?? 0,
      icon: Clock,
      accent: 'text-violet-700 bg-violet-50',
    },
  ];

  const activeWait = waitlist.filter((w) => w.status === 'WAITING' || w.status === 'READY');

  return (
    <div className="space-y-5 sm:space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">Operations Overview</h1>
          <p className="text-xs text-slate-500">
            Real-time table availability, guest counts, and seating queue across all zones.
          </p>
        </div>
        <button
          type="button"
          onClick={onGoToFloorPlan}
          className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Expand Floor Plan
        </button>
      </div>

      <DemoControlBar />

      {/* 6 KPI Cards: 2 cols on mobile, 3 cols on tablet/laptop, 6 cols at >=1400px */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 min-[1400px]:grid-cols-6">
        {kpis.map((k) => {
          const Icon = k.icon;
          return (
            <div
              key={k.label}
              className="min-w-0 rounded-xl border border-slate-200 bg-white p-3.5 sm:p-4 shadow-xs"
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-xs font-medium text-slate-500 leading-snug">{k.label}</span>
                <span className={`inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${k.accent}`}>
                  <Icon className="h-4 w-4" aria-hidden="true" />
                </span>
              </div>
              <div className="mt-2 text-2xl font-semibold tracking-tight text-slate-900">
                {k.value}
              </div>
            </div>
          );
        })}
      </div>

      {/* Main Dashboard Layout: stacked until sufficient room (~1340px), then 8:4 two-column split */}
      <div className="grid grid-cols-1 gap-5 sm:gap-6 min-[1340px]:grid-cols-12">
        <div className="min-w-0 min-[1340px]:col-span-8">
          <FloorPlanCanvas
            tables={tables}
            zones={settings?.zones || []}
            selectedTableId={activeSelected?.id ?? null}
            onSelectTable={setSelectedTable}
          />
        </div>

        {/* Queue Snapshot */}
        <section className="min-w-0 min-[1340px]:col-span-4 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Waiting Queue</h2>
              <p className="text-xs text-slate-500">{activeWait.length} party(s) waiting</p>
            </div>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 min-[1340px]:grid-cols-1">
            {activeWait.length === 0 ? (
              <p className="col-span-full py-8 text-center text-xs text-slate-500">
                No parties currently waiting for a table.
              </p>
            ) : (
              activeWait.slice(0, 6).map((w) => (
                <div
                  key={w.id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-200/80 bg-slate-50/70 px-3.5 py-2.5"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5 text-xs font-semibold text-slate-900">
                      <span className="truncate">{w.guest_name}</span>
                      {w.status === 'READY' && (
                        <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-700">
                          READY
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 truncate text-[11px] text-slate-500">
                      {w.party_size} guests • {w.preferred_zone}
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    <div className="text-xs font-semibold text-slate-900">
                      {w.estimated_wait_minutes === 0 ? 'Now' : `~${w.estimated_wait_minutes}m`}
                    </div>
                    <div className="text-[10px] text-slate-400">Predicted</div>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>

      <TableDetailDrawer table={activeSelected} onClose={() => setSelectedTable(null)} />
    </div>
  );
}
