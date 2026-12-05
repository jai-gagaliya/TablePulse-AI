import { useMemo, useState } from 'react';
import { AlertTriangle, Layers, Sparkles, Users } from 'lucide-react';
import type { RestaurantTable, TableStatus } from '../types';
import { LiveOccupancyDuration, SourceTag, TableStatusBadge } from './StatusBadges';

interface FloorPlanCanvasProps {
  tables: RestaurantTable[];
  zones: string[];
  selectedTableId: string | null;
  onSelectTable: (table: RestaurantTable) => void;
}

const CARD_STYLES: Record<TableStatus, string> = {
  AVAILABLE: 'border-emerald-300 bg-emerald-50/80 hover:bg-emerald-50 hover:border-emerald-400',
  OCCUPIED: 'border-rose-300 bg-rose-50/85 hover:bg-rose-50 hover:border-rose-400',
  NEEDS_CLEANING: 'border-amber-300 bg-amber-50/85 hover:bg-amber-50 hover:border-amber-400',
  RESERVED: 'border-blue-300 bg-blue-50/85 hover:bg-blue-50 hover:border-blue-400',
};

const DOT_STYLES: Record<TableStatus, string> = {
  AVAILABLE: 'bg-emerald-500',
  OCCUPIED: 'bg-rose-500',
  NEEDS_CLEANING: 'bg-amber-500',
  RESERVED: 'bg-blue-500',
};

export function FloorPlanCanvas({ tables, zones, selectedTableId, onSelectTable }: FloorPlanCanvasProps) {
  const [activeZone, setActiveZone] = useState<string>('All');
  const [viewMode, setViewMode] = useState<'spatial' | 'grid'>(() =>
    typeof window !== 'undefined' && window.innerWidth < 640 ? 'grid' : 'spatial'
  );

  const zoneOptions = useMemo(() => {
    const set = new Set<string>(['All', ...zones, ...tables.map((t) => t.zone)]);
    return Array.from(set);
  }, [zones, tables]);

  const filtered = useMemo(
    () => (activeZone === 'All' ? tables : tables.filter((t) => t.zone === activeZone)),
    [tables, activeZone]
  );

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3 sm:px-5 sm:py-3.5">
        <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Floor zones">
          {zoneOptions.map((zone) => {
            const active = zone === activeZone;
            return (
              <button
                key={zone}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setActiveZone(zone)}
                className={`rounded-lg px-2.5 sm:px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? 'bg-slate-900 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200 hover:text-slate-900'
                }`}
              >
                {zone}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-3 sm:gap-4">
          <div className="hidden md:flex items-center gap-3 text-xs text-slate-600">
            <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-emerald-500" />Available</span>
            <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-rose-500" />Occupied</span>
            <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-amber-500" />Cleaning</span>
            <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-blue-500" />Reserved</span>
          </div>
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode('spatial')}
              className={`rounded-md px-2.5 py-1 font-medium ${viewMode === 'spatial' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'}`}
            >
              Floor Map
            </button>
            <button
              type="button"
              onClick={() => setViewMode('grid')}
              className={`rounded-md px-2.5 py-1 font-medium ${viewMode === 'grid' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'}`}
            >
              Cards
            </button>
          </div>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="p-10 text-center text-sm text-slate-500">
          No tables configured in this zone yet. Administrators can add tables or activate Demo Mode to explore a sample floor plan.
        </div>
      ) : viewMode === 'spatial' ? (
        <div className="p-3 sm:p-4">
          <div
            className="floor-canvas-container relative aspect-[16/10] min-h-[340px] sm:min-h-[420px] max-h-[680px] w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-50/90"
            style={{
              backgroundImage:
                'radial-gradient(circle, rgba(148,163,184,0.28) 1px, transparent 1px)',
              backgroundSize: '20px 20px',
            }}
          >
            {filtered.map((tbl) => {
              const isSelected = tbl.id === selectedTableId;
              const isMerged = Boolean(tbl.is_merged && (tbl.constituent_physical_ids?.length ?? 0) > 1);
              // Keep percentage positions faithful to stored CV / floor coordinates while guarding canvas edges
              const clampedW = Math.max(isMerged ? 22 : 16, Math.min(62, tbl.floor_w || 16));
              const clampedH = Math.max(16, Math.min(48, tbl.floor_h || 18));
              const clampedX = Math.max(1.5, Math.min(98.5 - clampedW, tbl.floor_x));
              const clampedY = Math.max(2, Math.min(98 - clampedH, tbl.floor_y));

              return (
                <button
                  key={tbl.id}
                  type="button"
                  onClick={() => onSelectTable(tbl)}
                  style={{
                    left: `${clampedX}%`,
                    top: `${clampedY}%`,
                    width: `${clampedW}%`,
                    height: `${clampedH}%`,
                  }}
                  className={`absolute flex flex-col justify-between overflow-hidden rounded-xl border-2 p-1.5 @[520px]:p-2.5 text-left shadow-xs transition-all duration-500 ease-in-out ${
                    CARD_STYLES[tbl.status]
                  } ${isMerged ? 'ring-1 ring-indigo-300 border-dashed' : ''} ${
                    isSelected ? 'ring-2 ring-blue-600 ring-offset-2' : ''
                  }`}
                >
                  <div className="flex items-center justify-between gap-1 min-w-0">
                    <span className="flex items-center gap-1 text-xs @[520px]:text-sm font-semibold text-slate-900 truncate">
                      <span className={`h-2 w-2 @[520px]:h-2.5 @[520px]:w-2.5 shrink-0 rounded-full ${DOT_STYLES[tbl.status]}`} />
                      <span className="truncate">{tbl.table_number}</span>
                    </span>
                    <span className="hidden @[620px]:inline-flex shrink-0">
                      <SourceTag source={tbl.status_source} />
                    </span>
                  </div>

                  <div className="my-0.5 flex flex-wrap items-center gap-1 text-[10px] @[520px]:text-[11px] font-medium text-slate-600 min-w-0">
                    <span className="hidden @[560px]:inline truncate">{tbl.zone}</span>
                    {isMerged && (
                      <span className="inline-flex items-center gap-0.5 rounded bg-indigo-100 px-1 py-0.5 text-[9px] @[520px]:text-[10px] font-semibold text-indigo-800 truncate">
                        <Layers className="h-2.5 w-2.5 shrink-0" aria-hidden="true" />
                        <span className="truncate">Merged ({tbl.constituent_physical_ids?.join(' + ')})</span>
                      </span>
                    )}
                    {tbl.is_auto_detected && !isMerged && (
                      <span className="hidden @[520px]:inline-flex items-center gap-0.5 rounded bg-sky-100 px-1 py-0.5 text-[10px] font-medium text-sky-800">
                        <Sparkles className="h-2.5 w-2.5" aria-hidden="true" />
                        AI
                      </span>
                    )}
                    {tbl.occupancy_uncertain && (
                      <span
                        title="Occupancy boundary uncertain near merged/split seam"
                        className="inline-flex items-center gap-0.5 rounded bg-amber-100 px-1 py-0.5 text-[9px] @[520px]:text-[10px] font-semibold text-amber-800"
                      >
                        <AlertTriangle className="h-2.5 w-2.5 shrink-0" aria-hidden="true" />
                        <span className="hidden @[520px]:inline">Uncertain</span>
                      </span>
                    )}
                  </div>

                  <div className="flex items-center justify-between text-[11px] @[520px]:text-xs text-slate-700 min-w-0">
                    <span className="inline-flex items-center gap-1">
                      <Users className="h-3 w-3 shrink-0 text-slate-500" aria-hidden="true" />
                      {tbl.status === 'OCCUPIED' ? `${tbl.detected_people_count}/${tbl.capacity}` : tbl.capacity}
                    </span>
                    <span className="font-mono text-[10px] @[520px]:text-[11px] font-medium truncate">
                      <LiveOccupancyDuration occupiedSince={tbl.occupied_since} active={tbl.status === 'OCCUPIED'} />
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 p-3 sm:p-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {filtered.map((tbl) => {
            const isMerged = Boolean(tbl.is_merged && (tbl.constituent_physical_ids?.length ?? 0) > 1);
            return (
              <button
                key={tbl.id}
                type="button"
                onClick={() => onSelectTable(tbl)}
                className={`flex flex-col justify-between rounded-xl border p-4 text-left transition-all duration-300 ${
                  CARD_STYLES[tbl.status]
                } ${isMerged ? 'border-dashed ring-1 ring-indigo-300' : ''} ${
                  tbl.id === selectedTableId ? 'ring-2 ring-blue-600' : ''
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-base font-semibold text-slate-900 truncate">{tbl.table_number}</div>
                    <div className="text-xs text-slate-500 truncate">{tbl.zone} • {tbl.capacity} seats</div>
                    {isMerged && (
                      <div className="mt-1 inline-flex items-center gap-1 rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-800">
                        <Layers className="h-3 w-3" aria-hidden="true" />
                        Joined: {tbl.constituent_physical_ids?.join(' + ')}
                      </div>
                    )}
                  </div>
                  <TableStatusBadge status={tbl.status} />
                </div>
                <div className="mt-4 flex items-center justify-between border-t border-slate-200/70 pt-2.5 text-xs text-slate-600">
                  <SourceTag source={tbl.status_source} />
                  <span className="font-mono">
                    <LiveOccupancyDuration occupiedSince={tbl.occupied_since} active={tbl.status === 'OCCUPIED'} />
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
