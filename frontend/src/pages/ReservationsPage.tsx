import React, { useState } from 'react';
import { CalendarPlus, Check, X } from 'lucide-react';
import { api } from '../api/client';
import { useApp } from '../context/AppContext';

function toLocalDateTimeInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function ReservationsPage() {
  const { reservations, tables, settings, refreshAll } = useApp();
  const [guestName, setGuestName] = useState('');
  const [partySize, setPartySize] = useState(4);
  const [reservedFor, setReservedFor] = useState(() =>
    toLocalDateTimeInput(new Date(Date.now() + 60 * 60 * 1000))
  );
  const [tableId, setTableId] = useState('');
  const [preferredZone, setPreferredZone] = useState(settings?.zones?.[0] || 'Main Dining');
  const [notes, setNotes] = useState('');
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrorMsg(null);
    try {
      await api.createReservation({
        guest_name: guestName.trim(),
        party_size: partySize,
        reserved_for: new Date(reservedFor).toISOString(),
        table_id: tableId || null,
        preferred_zone: preferredZone,
        notes: notes.trim(),
      });
      setGuestName('');
      setNotes('');
      await refreshAll();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to create reservation');
    } finally {
      setBusy(false);
    }
  };

  const handleStatus = async (resId: string, status: 'SEATED' | 'COMPLETED' | 'CANCELLED') => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await api.updateReservation(resId, status);
      await refreshAll();
    } catch (err: unknown) {
      await refreshAll().catch(() => {});
      setErrorMsg(err instanceof Error ? err.message : 'Unable to update reservation status');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">Reservations</h1>
        <p className="text-xs text-slate-500">
          Assign upcoming reservations to tables (automatically highlights BLUE on the floor plan until seated or detected by CV).
        </p>
      </div>

      {errorMsg && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          {errorMsg}
        </div>
      )}

      <form onSubmit={handleCreate} className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
        <h2 className="text-sm font-semibold text-slate-900">New Reservation</h2>
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <div>
            <label htmlFor="res-name" className="block text-xs font-medium text-slate-700">Guest Name</label>
            <input
              id="res-name"
              type="text"
              required
              value={guestName}
              onChange={(e) => setGuestName(e.target.value)}
              placeholder="e.g., Chen Dinner"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="res-size" className="block text-xs font-medium text-slate-700">Party Size</label>
            <input
              id="res-size"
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
            <label htmlFor="res-time" className="block text-xs font-medium text-slate-700">Date & Time</label>
            <input
              id="res-time"
              type="datetime-local"
              required
              value={reservedFor}
              onChange={(e) => setReservedFor(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="res-zone" className="block text-xs font-medium text-slate-700">Zone</label>
            <select
              id="res-zone"
              value={preferredZone}
              onChange={(e) => setPreferredZone(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              {(settings?.zones || ['Main Dining', 'Window Booths', 'Patio', 'Bar Lounge']).map((z) => (
                <option key={z} value={z}>{z}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="res-table" className="block text-xs font-medium text-slate-700">Assign Table</label>
            <select
              id="res-table"
              value={tableId}
              onChange={(e) => setTableId(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="">Unassigned</option>
              {tables.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.table_number} ({t.capacity}p • {t.status})
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-end">
            <button
              type="submit"
              disabled={busy}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <CalendarPlus className="h-4 w-4" />
              Reserve
            </button>
          </div>
        </div>
      </form>

      <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
        {/* Mobile Card List */}
        <div className="divide-y divide-slate-100 md:hidden">
          {reservations.length === 0 ? (
            <div className="px-4 py-8 text-center text-xs text-slate-500">No reservations scheduled.</div>
          ) : (
            reservations.map((r) => (
              <div key={r.id} className="space-y-2.5 p-4">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-slate-900 truncate">{r.guest_name}</div>
                    <div className="text-xs text-slate-500">
                      {r.party_size} guests • {r.table_number ? `Table ${r.table_number}` : 'Unassigned'} • {r.preferred_zone}
                    </div>
                    <div className="mt-0.5 text-xs text-slate-500">
                      {new Date(r.reserved_for).toLocaleString([], {
                        month: 'short',
                        day: 'numeric',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </div>
                  </div>
                  <span
                    className={`shrink-0 inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      r.status === 'UPCOMING'
                        ? 'bg-blue-50 text-blue-700'
                        : r.status === 'SEATED'
                        ? 'bg-emerald-50 text-emerald-700'
                        : 'bg-slate-100 text-slate-600'
                    }`}
                  >
                    {r.status}
                  </span>
                </div>
                {r.status === 'UPCOMING' && (
                  <div className="flex items-center gap-2 pt-1">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleStatus(r.id, 'SEATED')}
                      className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                    >
                      <Check className="h-3.5 w-3.5" />
                      Seat
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleStatus(r.id, 'CANCELLED')}
                      aria-label={`Cancel ${r.guest_name}`}
                      className="rounded-lg border border-slate-200 p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                )}
                {r.status === 'SEATED' && (
                  <div className="flex items-center gap-2 pt-1">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleStatus(r.id, 'COMPLETED')}
                      className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <Check className="h-3.5 w-3.5" />
                      Complete
                    </button>
                  </div>
                )}
              </div>
            ))
          )}
        </div>

        <div tabIndex={0} role="region" aria-label="Reservations list" className="hidden md:block table-scroll-region">
          <table className="min-w-full border-collapse text-left text-sm">
            <thead className="bg-slate-50 text-xs font-medium text-slate-500">
              <tr>
                <th className="px-5 py-3">Guest</th>
                <th className="px-4 py-3">Party</th>
                <th className="px-4 py-3">Time</th>
                <th className="px-4 py-3">Table / Zone</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-5 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {reservations.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-5 py-8 text-center text-xs text-slate-500">
                    No reservations scheduled.
                  </td>
                </tr>
              ) : (
                reservations.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50/70">
                    <th className="px-5 py-3.5 font-medium text-slate-900">{r.guest_name}</th>
                    <td className="px-4 py-3.5 text-xs text-slate-700">{r.party_size} guests</td>
                    <td className="px-4 py-3.5 text-xs text-slate-700">
                      {new Date(r.reserved_for).toLocaleString([], {
                        month: 'short',
                        day: 'numeric',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-700">
                      {r.table_number ? `Table ${r.table_number}` : 'Unassigned'} • {r.preferred_zone}
                    </td>
                    <td className="px-4 py-3.5">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ${
                          r.status === 'UPCOMING'
                            ? 'bg-blue-50 text-blue-700'
                            : r.status === 'SEATED'
                            ? 'bg-emerald-50 text-emerald-700'
                            : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {r.status}
                      </span>
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      {r.status === 'UPCOMING' && (
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleStatus(r.id, 'SEATED')}
                            className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                          >
                            <Check className="h-3.5 w-3.5" />
                            Seat
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleStatus(r.id, 'CANCELLED')}
                            aria-label={`Cancel ${r.guest_name}`}
                            className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          >
                            <X className="h-4 w-4" />
                          </button>
                        </div>
                      )}
                      {r.status === 'SEATED' && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleStatus(r.id, 'COMPLETED')}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                        >
                          <Check className="h-3.5 w-3.5" />
                          Complete
                        </button>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
