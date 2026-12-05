import React, { useState } from 'react';
import { Info, Plus, UserCheck, XCircle } from 'lucide-react';
import { api } from '../api/client';
import { useApp } from '../context/AppContext';

export function WaitlistPage() {
  const { waitlist, tables, settings, refreshWaitlist, refreshAll } = useApp();
  const [guestName, setGuestName] = useState('');
  const [partySize, setPartySize] = useState(2);
  const [preferredZone, setPreferredZone] = useState('Any');
  const [phone, setPhone] = useState('');
  const [notes, setNotes] = useState('');
  const [seatChoice, setSeatChoice] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const availableTables = tables.filter((t) => t.status === 'AVAILABLE');

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.addWaitlist({
        guest_name: guestName.trim(),
        party_size: partySize,
        preferred_zone: preferredZone,
        phone: phone.trim(),
        notes: notes.trim(),
      });
      setGuestName('');
      setPhone('');
      setNotes('');
      await refreshWaitlist();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to add party');
    } finally {
      setBusy(false);
    }
  };

  const handleSeat = async (entryId: string, fallbackTableId: string) => {
    const selected = seatChoice[entryId];
    const tid = availableTables.some((t) => t.id === selected) ? selected : fallbackTableId;
    if (!tid) return;
    setBusy(true);
    setError(null);
    try {
      // Revalidate live table status before submitting to prevent stale walk-in assignments
      const latestTables = await api.listTables();
      const target = latestTables.find((t) => t.id === tid);
      if (!target || target.status !== 'AVAILABLE') {
        await refreshAll();
        setError(
          target
            ? `Table ${target.table_number} is now ${target.status} and cannot be assigned to a walk-in. Please choose an available table.`
            : 'Selected table is no longer available.'
        );
        return;
      }
      await api.seatWaitlist(entryId, tid);
      await refreshAll();
    } catch (err: unknown) {
      await refreshAll().catch(() => {});
      setError(err instanceof Error ? err.message : 'Unable to seat party');
    } finally {
      setBusy(false);
    }
  };

  const handleCancel = async (entryId: string) => {
    setBusy(true);
    setError(null);
    try {
      await api.cancelWaitlist(entryId);
      await refreshWaitlist();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Unable to cancel waiting list entry');
    } finally {
      setBusy(false);
    }
  };

  const activeEntries = waitlist.filter((w) => w.status === 'WAITING' || w.status === 'READY');
  const pastEntries = waitlist.filter((w) => w.status === 'SEATED' || w.status === 'CANCELLED').slice(-8).reverse();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">Waiting List</h1>
        <p className="text-xs text-slate-500">
          Manage walk-in guests and seat parties as tables open. Estimated wait times are model predictions from live occupancy and historical dining duration, not guarantees.
        </p>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          {error}
        </div>
      )}

      {/* Add Party Form */}
      <form onSubmit={handleAdd} className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
        <h2 className="text-sm font-semibold text-slate-900">Add Party to Queue</h2>
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
          <div>
            <label htmlFor="wl-name" className="block text-xs font-medium text-slate-700">Guest / Party Name</label>
            <input
              id="wl-name"
              type="text"
              required
              placeholder="e.g., Alvarez Party"
              value={guestName}
              onChange={(e) => setGuestName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="wl-size" className="block text-xs font-medium text-slate-700">Party Size</label>
            <input
              id="wl-size"
              type="number"
              min={1}
              max={20}
              required
              value={partySize}
              onChange={(e) => setPartySize(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="wl-zone" className="block text-xs font-medium text-slate-700">Preferred Area</label>
            <select
              id="wl-zone"
              value={preferredZone}
              onChange={(e) => setPreferredZone(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="Any">Any Zone</option>
              {(settings?.zones || ['Main Dining', 'Window Booths', 'Patio', 'Bar Lounge']).map((z) => (
                <option key={z} value={z}>{z}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="wl-phone" className="block text-xs font-medium text-slate-700">Phone (optional)</label>
            <input
              id="wl-phone"
              type="tel"
              placeholder="+1 555-0102"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex items-end">
            <button
              type="submit"
              disabled={busy}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              Add to Queue
            </button>
          </div>
        </div>
      </form>

      {/* Active Queue Table */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3 sm:px-5 sm:py-3.5">
          <h2 className="text-sm font-semibold text-slate-900">Active Waiting List ({activeEntries.length})</h2>
          <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
            <Info className="h-3.5 w-3.5 shrink-0" />
            Wait estimates are live predictions, not guaranteed times
          </span>
        </div>

        {/* Mobile Card Stack */}
        <div className="divide-y divide-slate-100 md:hidden">
          {activeEntries.length === 0 ? (
            <div className="px-4 py-8 text-center text-xs text-slate-500">No parties currently waiting.</div>
          ) : (
            activeEntries.map((entry) => {
              const fitTables = availableTables.filter((t) => t.capacity >= entry.party_size);
              const defaultTid = fitTables[0]?.id || '';
              return (
                <div key={entry.id} className="space-y-3 p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5 text-sm font-semibold text-slate-900">
                        <span>{entry.guest_name}</span>
                        {entry.status === 'READY' && (
                          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                            READY
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 text-xs text-slate-500">
                        {entry.party_size} guests • {entry.preferred_zone} • Arrived{' '}
                        {new Date(entry.arrived_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                      </div>
                    </div>
                    <div className="shrink-0 text-right">
                      <div className="text-xs font-semibold text-slate-900">
                        {entry.estimated_wait_minutes === 0 ? 'Ready now' : `~${entry.estimated_wait_minutes} min`}
                      </div>
                      <div className="text-[10px] text-slate-400">{entry.prediction_basis}</div>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {fitTables.length > 0 ? (
                      <select
                        aria-label={`Select table for ${entry.guest_name} mobile`}
                        value={seatChoice[entry.id] || defaultTid}
                        onChange={(e) => setSeatChoice((p) => ({ ...p, [entry.id]: e.target.value }))}
                        className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                      >
                        {fitTables.map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.table_number} ({t.zone}, {t.capacity}p)
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="flex-1 text-xs text-slate-400">No {entry.party_size}+ table free</span>
                    )}
                    <button
                      type="button"
                      disabled={busy || fitTables.length === 0}
                      onClick={() => handleSeat(entry.id, defaultTid)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
                    >
                      <UserCheck className="h-3.5 w-3.5" />
                      Seat
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleCancel(entry.id)}
                      aria-label={`Cancel ${entry.guest_name}`}
                      className="rounded-lg border border-slate-200 p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                    >
                      <XCircle className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div tabIndex={0} role="region" aria-label="Active waiting list" className="hidden md:block table-scroll-region">
          <table className="min-w-full border-collapse text-left text-sm">
            <thead className="bg-slate-50 text-xs font-medium text-slate-500">
              <tr>
                <th className="px-5 py-3">Guest</th>
                <th className="px-4 py-3">Party</th>
                <th className="px-4 py-3">Area</th>
                <th className="px-4 py-3">Arrived</th>
                <th className="px-4 py-3">Est. Wait (Prediction)</th>
                <th className="px-4 py-3">Assign Table</th>
                <th className="px-5 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {activeEntries.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-5 py-8 text-center text-xs text-slate-500">
                    No parties currently waiting.
                  </td>
                </tr>
              ) : (
                activeEntries.map((entry) => {
                  const fitTables = availableTables.filter((t) => t.capacity >= entry.party_size);
                  const defaultTid = fitTables[0]?.id || '';
                  return (
                    <tr key={entry.id} className="hover:bg-slate-50/70">
                      <th className="px-5 py-3.5 font-medium text-slate-900">
                        <div className="flex items-center gap-2">
                          <span>{entry.guest_name}</span>
                          {entry.status === 'READY' && (
                            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                              READY TO SEAT
                            </span>
                          )}
                        </div>
                      </th>
                      <td className="px-4 py-3.5 text-xs text-slate-700">{entry.party_size} guests</td>
                      <td className="px-4 py-3.5 text-xs text-slate-700">{entry.preferred_zone}</td>
                      <td className="px-4 py-3.5 text-xs text-slate-500">
                        {new Date(entry.arrived_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                      </td>
                      <td className="px-4 py-3.5">
                        <div className="text-xs font-semibold text-slate-900">
                          {entry.estimated_wait_minutes === 0 ? 'Ready now' : `~${entry.estimated_wait_minutes} min`}
                        </div>
                        <div className="text-[10px] text-slate-400">{entry.prediction_basis}</div>
                      </td>
                      <td className="px-4 py-3.5">
                        {fitTables.length > 0 ? (
                          <select
                            aria-label={`Select table for ${entry.guest_name}`}
                            value={seatChoice[entry.id] || defaultTid}
                            onChange={(e) => setSeatChoice((p) => ({ ...p, [entry.id]: e.target.value }))}
                            className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                          >
                            {fitTables.map((t) => (
                              <option key={t.id} value={t.id}>
                                {t.table_number} ({t.zone}, {t.capacity}p)
                              </option>
                            ))}
                          </select>
                        ) : (
                          <span className="text-xs text-slate-400">No {entry.party_size}+ table free</span>
                        )}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={busy || fitTables.length === 0}
                            onClick={() => handleSeat(entry.id, defaultTid)}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
                          >
                            <UserCheck className="h-3.5 w-3.5" />
                            Seat
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleCancel(entry.id)}
                            aria-label={`Cancel ${entry.guest_name}`}
                            className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          >
                            <XCircle className="h-4 w-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {pastEntries.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Recent Seated / Cancelled</h3>
          <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {pastEntries.map((p) => (
              <div key={p.id} className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs">
                <div className="font-medium text-slate-800">{p.guest_name} ({p.party_size})</div>
                <div className="text-[11px] text-slate-500">
                  {p.status} {p.status === 'SEATED' ? `• waited ${p.estimated_wait_minutes}m` : ''}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
