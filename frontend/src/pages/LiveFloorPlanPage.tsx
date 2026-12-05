import { useState } from 'react';
import { FloorPlanCanvas } from '../components/FloorPlanCanvas';
import { TableDetailDrawer } from '../components/TableDetailDrawer';
import { useApp } from '../context/AppContext';
import type { RestaurantTable } from '../types';

export function LiveFloorPlanPage() {
  const { tables, settings } = useApp();
  const [selected, setSelected] = useState<RestaurantTable | null>(null);
  const activeSelected = selected ? tables.find((t) => t.id === selected.id) ?? null : null;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">Live Restaurant Floor Plan</h1>
        <p className="text-xs text-slate-500">
          Tap any table to inspect occupancy duration, camera linkage, or apply manual cleaning/reservation overrides.
        </p>
      </div>

      <FloorPlanCanvas
        tables={tables}
        zones={settings?.zones || []}
        selectedTableId={activeSelected?.id ?? null}
        onSelectTable={setSelected}
      />

      <TableDetailDrawer table={activeSelected} onClose={() => setSelected(null)} />
    </div>
  );
}
