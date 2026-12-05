import { useEffect, useRef, useState } from 'react';
import { Camera, CheckCircle2, Clock, Plus, ReceiptIndianRupee, Search, Sparkles, Trash2, UserCheck, Users, X } from 'lucide-react';
import { api } from '../api/client';
import { useApp } from '../context/AppContext';
import type { AgeGroup, IntelCustomer, PaymentMethod, RestaurantTable, TableStatus } from '../types';
import { LiveOccupancyDuration, SourceTag, TableStatusBadge } from './StatusBadges';

interface TableDetailDrawerProps {
  table: RestaurantTable | null;
  onClose: () => void;
}

export function TableDetailDrawer({ table, onClose }: TableDetailDrawerProps) {
  const { cameras, waitlist, refreshWaitlist, refreshAll } = useApp();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [billSuccess, setBillSuccess] = useState<string | null>(null);
  const [notes, setNotes] = useState('');

  // Optional Close / Record Bill workflow state
  const [billOpen, setBillOpen] = useState(false);
  const [menuCatalog, setMenuCatalog] = useState<Array<{ item_name: string; category: string; unit_price_inr: number }>>([]);
  const [selectedMenuIdx, setSelectedMenuIdx] = useState(0);
  const [billItems, setBillItems] = useState<Array<{ item_name: string; category: string; quantity: number; unit_price_inr: number }>>([]);
  const [discountInr, setDiscountInr] = useState(0);
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>('UPI');
  const [custPhone, setCustPhone] = useState('');
  const [custName, setCustName] = useState('');
  const [custAgeGroup, setCustAgeGroup] = useState<AgeGroup | ''>('');
  const [custConsent, setCustConsent] = useState(false);
  const [lookupResult, setLookupResult] = useState<{ checked: boolean; customer: IntelCustomer | null }>({
    checked: false,
    customer: null,
  });
  const [markCleanAfterBill, setMarkCleanAfterBill] = useState(true);

  const tableId = table?.id ?? null;

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (tableId && table) {
      setNotes(table.notes || '');
      setError(null);
      setBillSuccess(null);
      setBillOpen(false);
      setCustPhone('');
      setCustName('');
      setCustAgeGroup('');
      setCustConsent(false);
      setDiscountInr(0);
      setLookupResult({ checked: false, customer: null });
      if (!dlg.open) dlg.showModal();
      api.getMenuCatalog().then((cat) => {
        setMenuCatalog(cat);
        setSelectedMenuIdx(0);
        if (cat.length > 0) {
          setBillItems([{ ...cat[0], quantity: 1 }]);
        }
      }).catch((err: unknown) => {
        setError(err instanceof Error ? err.message : 'Failed to load menu catalog');
      });
    } else if (dlg.open) {
      dlg.close();
    }
    // Only reset drawer state when switching to a different table ID (not on WS status refresh)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tableId]);

  if (!table) {
    return <dialog ref={dialogRef} className="hidden" aria-label="Table details" />;
  }

  const linkedCamera = cameras.find((c) => c.id === table.camera_id);
  const activeWaitlist = waitlist.filter((w) => w.status === 'WAITING' || w.status === 'READY');

  const handleStatusChange = async (newStatus: TableStatus) => {
    setBusy(true);
    setError(null);
    try {
      await api.overrideTableStatus(table.id, { status: newStatus, notes });
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to update status');
    } finally {
      setBusy(false);
    }
  };

  const handleSeatParty = async (entryId: string) => {
    setBusy(true);
    setError(null);
    try {
      await api.seatWaitlist(entryId, table.id);
      await refreshWaitlist();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to seat party');
    } finally {
      setBusy(false);
    }
  };

  const handleLookupCustomer = async () => {
    if (!custPhone.trim()) return;
    setError(null);
    try {
      const res = await api.lookupCustomerByPhone(custPhone.trim(), 'genuine');
      setLookupResult({ checked: true, customer: res.customer });
      if (res.customer) {
        setCustName(res.customer.full_name);
        if (res.customer.age_group) setCustAgeGroup(res.customer.age_group);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Phone lookup failed');
    }
  };

  const grossInr = billItems.reduce((acc, it) => acc + it.unit_price_inr * it.quantity, 0);
  const safeDiscInr = Math.min(grossInr, Math.max(0, discountInr));
  const taxableInr = Math.max(0, grossInr - safeDiscInr);
  const taxInr = Math.round(taxableInr * 0.05 * 100) / 100;
  const netInr = Math.round((taxableInr + taxInr) * 100) / 100;

  const handleCloseBill = async (e: React.FormEvent) => {
    e.preventDefault();
    if (billItems.length === 0) {
      setError('Add at least one bill item before closing the bill.');
      return;
    }
    setBusy(true);
    setError(null);
    setBillSuccess(null);
    try {
      const hasAnyCustField = Boolean(custPhone.trim() || custName.trim() || custAgeGroup);
      const closed = await api.closeTableBill({
        table_id: table.id,
        table_number: table.table_number,
        party_size: table.detected_people_count > 0 ? table.detected_people_count : null,
        items: billItems,
        discount_inr: safeDiscInr,
        tax_rate_pct: 5.0,
        payment_method: paymentMethod,
        customer: hasAnyCustField
          ? {
            customer_name: custName.trim() || null,
            phone: custPhone.trim() || null,
            age_group: custAgeGroup || null,
            consent_granted: custConsent,
          }
          : null,
        mark_table_needs_cleaning: markCleanAfterBill,
      });
      setBillSuccess(
        `Bill ${closed.bill_number} recorded (₹${closed.net_inr.toFixed(2)}) — ${closed.customer_id ? `Linked to ${closed.customer_name}` : 'Recorded anonymously'
        }.`
      );
      setBillOpen(false);
      await refreshAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to close bill');
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      onClose={onClose}
      onClick={(e) => {
        const dlg = dialogRef.current;
        if (!dlg || e.target !== dlg) return;
        const r = dlg.getBoundingClientRect();
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) {
          onClose();
        }
      }}
      aria-labelledby="table-detail-title"
      className="m-auto w-[calc(100%-1.5rem)] sm:w-full max-w-lg max-h-[90dvh] flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white p-0 text-slate-900 shadow-2xl"
    >
      <div className="flex shrink-0 items-center justify-between border-b border-slate-200 px-4 py-3.5 sm:px-6 sm:py-4">
        <div className="min-w-0">
          <h1 id="table-detail-title" className="text-lg font-semibold text-slate-900 truncate">
            Table {table.table_number}
          </h1>
          <p className="text-xs text-slate-500">
            {table.zone} • Capacity {table.capacity} guests
            {table.is_merged && table.constituent_physical_ids && table.constituent_physical_ids.length > 1
              ? ` • Joined from ${table.constituent_physical_ids.join(', ')}`
              : ''}
          </p>
          {table.occupancy_uncertain && (
            <p className="mt-1 text-[11px] font-medium text-amber-700">
              Boundary occupancy is flagged as uncertain near the physical table seam.
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close table details"
          className="shrink-0 rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto overscroll-contain p-4 sm:p-6">
        {error && (
          <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}
        {billSuccess && (
          <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
            {billSuccess}
          </div>
        )}

        <div className="grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div>
            <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">Current Status</div>
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              <TableStatusBadge status={table.status} />
              <SourceTag source={table.status_source} />
            </div>
          </div>
          <div>
            <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">Occupancy Duration</div>
            <div className="mt-1 font-mono text-sm font-semibold text-slate-900">
              <LiveOccupancyDuration occupiedSince={table.occupied_since} active={table.status === 'OCCUPIED'} />
            </div>
          </div>
          <div>
            <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">Detected Guests</div>
            <div className="mt-1 flex items-center gap-1.5 text-sm font-medium text-slate-800">
              <Users className="h-4 w-4 text-slate-400" />
              {table.detected_people_count} / {table.capacity}
            </div>
          </div>
          <div>
            <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">Camera Feed</div>
            <div className="mt-1 flex items-center gap-1.5 text-xs text-slate-700">
              <Camera className="h-3.5 w-3.5 text-slate-400" />
              {linkedCamera ? linkedCamera.name : 'Unassigned'}
            </div>
          </div>
        </div>

        <div>
          <label htmlFor="table-override-notes" className="block text-xs font-medium text-slate-700">
            Staff Notes / Override Reason
          </label>
          <input
            id="table-override-notes"
            type="text"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Optional note (e.g., high chair requested, AI correction)"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
          />
        </div>

        <div>
          <div className="mb-2 text-xs font-medium text-slate-700">
            Operational Actions & Manual Overrides
          </div>
          <div className="grid grid-cols-1 gap-2 min-[380px]:grid-cols-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => handleStatusChange('AVAILABLE')}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-xs font-semibold text-emerald-700 hover:bg-emerald-100 disabled:opacity-50"
            >
              <CheckCircle2 className="h-4 w-4" />
              Mark Available
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => handleStatusChange('NEEDS_CLEANING')}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-50"
            >
              <Sparkles className="h-4 w-4" />
              Needs Cleaning
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => handleStatusChange('RESERVED')}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2.5 text-xs font-semibold text-blue-700 hover:bg-blue-100 disabled:opacity-50"
            >
              <Clock className="h-4 w-4" />
              Mark Reserved
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => handleStatusChange('OCCUPIED')}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
            >
              <Users className="h-4 w-4" />
              Override Occupied
            </button>
          </div>
        </div>

        {table.status === 'AVAILABLE' && activeWaitlist.length > 0 && (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="mb-2 text-xs font-semibold text-slate-800">
              Seat Waiting Party at {table.table_number}
            </div>
            <div className="space-y-2 max-h-40 overflow-y-auto">
              {activeWaitlist
                .filter((w) => w.party_size <= table.capacity)
                .map((w) => (
                  <div
                    key={w.id}
                    className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs"
                  >
                    <div>
                      <span className="font-semibold text-slate-900">{w.guest_name}</span>
                      <span className="ml-2 text-slate-500">{w.party_size} guests • {w.preferred_zone}</span>
                    </div>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleSeatParty(w.id)}
                      className="rounded-md bg-slate-900 px-2.5 py-1 font-medium text-white hover:bg-slate-800"
                    >
                      Seat Here
                    </button>
                  </div>
                ))}
            </div>
          </div>
        )}

        {/* Integrated Optional Billing & Consented Customer Association */}
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
          <div className="flex items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                <ReceiptIndianRupee className="h-4 w-4 text-slate-700" />
                Billing & Optional Guest Association
              </div>
              <p className="text-[11px] text-slate-500">
                Record table bill items cleanly. Customer info & consent are strictly optional.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setBillOpen((v) => !v)}
              className="shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100"
            >
              {billOpen ? 'Hide Billing' : 'Close / Record Bill'}
            </button>
          </div>

          {billOpen && (
            <form onSubmit={handleCloseBill} className="mt-3 space-y-3 border-t border-slate-200 pt-3">
              {/* Quick-add menu item */}
              <div className="flex flex-col gap-2 sm:flex-row">
                <select
                  aria-label="Menu item to add"
                  value={selectedMenuIdx}
                  onChange={(e) => setSelectedMenuIdx(Number(e.target.value))}
                  className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  {menuCatalog.map((m, idx) => (
                    <option key={`${m.item_name}-${idx}`} value={idx}>
                      {m.item_name} ({m.category}) — ₹{m.unit_price_inr}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => {
                    const chosen = menuCatalog[selectedMenuIdx];
                    if (!chosen) return;
                    setBillItems((prev) => {
                      const idx = prev.findIndex((p) => p.item_name === chosen.item_name);
                      if (idx >= 0) {
                        return prev.map((p, i) => (i === idx ? { ...p, quantity: p.quantity + 1 } : p));
                      }
                      return [...prev, { ...chosen, quantity: 1 }];
                    });
                  }}
                  className="inline-flex items-center justify-center gap-1 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add Item
                </button>
              </div>

              {/* Current bill line items */}
              <div className="space-y-1.5 max-h-36 overflow-y-auto">
                {billItems.map((it, idx) => (
                  <div
                    key={`${it.item_name}-${idx}`}
                    className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                  >
                    <div className="min-w-0 flex-1 truncate font-medium text-slate-800">
                      {it.item_name} <span className="text-slate-400">₹{it.unit_price_inr}</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <input
                        type="number"
                        min={1}
                        max={50}
                        aria-label={`Quantity for ${it.item_name}`}
                        value={it.quantity}
                        onChange={(e) => {
                          const qty = Math.max(1, Number(e.target.value) || 1);
                          setBillItems((prev) => prev.map((p, i) => (i === idx ? { ...p, quantity: qty } : p)));
                        }}
                        className="w-12 rounded border border-slate-300 px-1.5 py-0.5 text-center text-xs"
                      />
                      <span className="w-14 text-right font-mono font-semibold text-slate-900">
                        ₹{(it.unit_price_inr * it.quantity).toFixed(0)}
                      </span>
                      <button
                        type="button"
                        aria-label={`Remove ${it.item_name}`}
                        onClick={() => setBillItems((prev) => prev.filter((_, i) => i !== idx))}
                        className="text-slate-400 hover:text-rose-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-2 gap-2 text-xs">
                <div>
                  <label htmlFor="bill-discount-input" className="block text-[11px] font-medium text-slate-600">
                    Discount (₹)
                  </label>
                  <input
                    id="bill-discount-input"
                    type="number"
                    min={0}
                    max={grossInr}
                    value={discountInr}
                    onChange={(e) => setDiscountInr(Math.max(0, Number(e.target.value) || 0))}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label htmlFor="bill-pay-method" className="block text-[11px] font-medium text-slate-600">
                    Payment Method
                  </label>
                  <select
                    id="bill-pay-method"
                    value={paymentMethod}
                    onChange={(e) => setPaymentMethod(e.target.value as PaymentMethod)}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  >
                    <option value="UPI">UPI</option>
                    <option value="CARD">Card</option>
                    <option value="CASH">Cash</option>
                    <option value="WALLET">Wallet</option>
                  </select>
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs space-y-0.5">
                <div className="flex justify-between text-slate-500">
                  <span>Gross • Discount • GST (5%)</span>
                  <span>₹{grossInr.toFixed(2)} − ₹{safeDiscInr.toFixed(2)} + ₹{taxInr.toFixed(2)}</span>
                </div>
                <div className="flex justify-between font-semibold text-slate-900">
                  <span>Total Payable</span>
                  <span className="font-mono">₹{netInr.toFixed(2)}</span>
                </div>
              </div>

              {/* Optional Customer Section */}
              <div className="rounded-lg border border-slate-200 bg-white p-3 space-y-2">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                  Optional Customer Details (Leave blank for anonymous bill)
                </div>
                <div className="flex gap-1.5">
                  <input
                    type="tel"
                    placeholder="Mobile number (optional)"
                    aria-label="Customer mobile number"
                    value={custPhone}
                    onChange={(e) => {
                      setCustPhone(e.target.value);
                      setLookupResult({ checked: false, customer: null });
                    }}
                    className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    onClick={handleLookupCustomer}
                    disabled={!custPhone.trim()}
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                  >
                    <Search className="h-3.5 w-3.5" />
                    Lookup
                  </button>
                </div>

                {lookupResult.checked && (
                  <div className="text-[11px]">
                    {lookupResult.customer ? (
                      <span className="inline-flex items-center gap-1 font-medium text-emerald-700">
                        <UserCheck className="h-3.5 w-3.5" />
                        Returning guest: {lookupResult.customer.full_name} ({lookupResult.customer.total_visits} visits)
                      </span>
                    ) : (
                      <span className="text-slate-500">No existing profile for this mobile number.</span>
                    )}
                  </div>
                )}

                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <input
                    type="text"
                    placeholder="Customer name (optional)"
                    aria-label="Customer name"
                    value={custName}
                    onChange={(e) => setCustName(e.target.value)}
                    className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                  />
                  <select
                    aria-label="Customer age group"
                    value={custAgeGroup}
                    onChange={(e) => setCustAgeGroup(e.target.value as AgeGroup | '')}
                    className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                  >
                    <option value="">Age group: Unknown / Not provided</option>
                    <option value="UNDER_18">Under 18</option>
                    <option value="18_24">18–24</option>
                    <option value="25_39">25–39</option>
                    <option value="40_59">40–59</option>
                    <option value="60_PLUS">60+</option>
                  </select>
                </div>

                <label className="flex items-start gap-2 pt-1 text-[11px] text-slate-700">
                  <input
                    type="checkbox"
                    checked={custConsent}
                    onChange={(e) => setCustConsent(e.target.checked)}
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 rounded border-slate-300 accent-slate-900"
                  />
                  <span>
                    <strong>Customer Consent:</strong> Customer explicitly agrees to link this bill and mobile number
                    to their loyalty purchase history. Leaving this unchecked records the bill anonymously.
                  </span>
                </label>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-600">
                  <input
                    type="checkbox"
                    checked={markCleanAfterBill}
                    onChange={(e) => setMarkCleanAfterBill(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-slate-300 accent-slate-900"
                  />
                  Mark table Needs Cleaning
                </label>
                <button
                  type="submit"
                  disabled={busy}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
                >
                  <ReceiptIndianRupee className="h-3.5 w-3.5" />
                  Close & Record Bill
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </dialog>
  );
}
