import React, { useEffect, useRef, useState } from 'react';
import { Eye, Plus, Search, ShieldOff, UserCheck, X } from 'lucide-react';
import { api } from '../../api/client';
import type { AgeGroup, IntelBill, IntelCustomer, IntelDataScope } from '../../types';

const inrFmt = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 });

const AGE_LABELS: Record<string, string> = {
  UNDER_18: 'Under 18',
  '18_24': '18–24',
  '25_39': '25–39',
  '40_59': '40–59',
  '60_PLUS': '60+',
};

export function CustomerDatabaseTab({ dataScope }: { dataScope: IntelDataScope }) {
  const [customers, setCustomers] = useState<IntelCustomer[]>([]);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState('');
  const [ageFilter, setAgeFilter] = useState('');
  const [sortBy, setSortBy] = useState<'last_visit' | 'total_visits' | 'total_spent'>('last_visit');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Add consented customer modal state
  const [showAdd, setShowAdd] = useState(false);
  const [newName, setNewName] = useState('');
  const [newPhone, setNewPhone] = useState('');
  const [newAge, setNewAge] = useState<AgeGroup | ''>('');
  const [newConsent, setNewConsent] = useState(false);

  // Profile dialog state
  const profileDialogRef = useRef<HTMLDialogElement | null>(null);
  const [profileLoading, setProfileLoading] = useState(false);
  const [selectedProfile, setSelectedProfile] = useState<{
    customer: IntelCustomer;
    bills: IntelBill[];
    frequent_items: Array<{ item_name: string; category: string; quantity: number; total_spent_inr: number }>;
    consent_history: Array<{ id: string; action: string; recorded_by: string; notes: string; created_at: string }>;
  } | null>(null);
  const [editName, setEditName] = useState('');
  const [editAge, setEditAge] = useState<AgeGroup | ''>('');
  const [withdrawReason, setWithdrawReason] = useState('Customer requested consent withdrawal');

  const fetchList = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listCustomers({
        search: search.trim() || undefined,
        age_group: ageFilter || undefined,
        sort_by: sortBy,
        data_scope: dataScope,
        limit: 100,
      });
      setCustomers(res.items);
      setTotal(res.total);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to load customers');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchList();
  }, [search, ageFilter, sortBy, dataScope]);

  const openProfile = async (custId: string) => {
    setProfileLoading(true);
    setSelectedProfile(null);
    const dlg = profileDialogRef.current;
    if (dlg && !dlg.open) dlg.showModal();
    try {
      const p = await api.getCustomerProfile(custId);
      setSelectedProfile(p);
      setEditName(p.customer.full_name);
      setEditAge(p.customer.age_group || '');
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Unable to open customer profile');
      dlg?.close();
    } finally {
      setProfileLoading(false);
    }
  };

  const handleCreateCustomer = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api.createCustomerWithConsent({
        full_name: newName.trim(),
        phone: newPhone.trim(),
        age_group: newAge || null,
        consent_granted: newConsent,
      });
      setShowAdd(false);
      setNewName('');
      setNewPhone('');
      setNewAge('');
      setNewConsent(false);
      await fetchList();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Unable to create customer profile');
    }
  };

  const handleSaveProfileUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProfile) return;
    const upd = await api.updateCustomerProfile(selectedProfile.customer.id, {
      full_name: editName.trim(),
      age_group: editAge || null,
      clear_age_group: editAge === '',
    });
    setSelectedProfile({ ...selectedProfile, customer: upd });
    await fetchList();
  };

  const handleWithdrawConsent = async () => {
    if (!selectedProfile) return;
    await api.withdrawCustomerConsent(selectedProfile.customer.id, withdrawReason);
    profileDialogRef.current?.close();
    setSelectedProfile(null);
    await fetchList();
  };

  return (
    <div className="space-y-4">
      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          {error}
        </div>
      )}

      {/* Search & Filter Toolbar */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Consented Customer Directory ({total})</h2>
            <p className="text-xs text-slate-500">
              Normalized mobile-indexed profiles created strictly with explicit purchase-history consent.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowAdd((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Consented Customer
          </button>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
            <input
              type="search"
              placeholder="Search customer name or mobile..."
              aria-label="Search customer name or mobile"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full rounded-lg border border-slate-300 py-2 pl-8 pr-3 text-xs"
            />
          </div>
          <select
            aria-label="Filter by age group"
            value={ageFilter}
            onChange={(e) => setAgeFilter(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
          >
            <option value="">All Age Groups</option>
            <option value="UNDER_18">Under 18</option>
            <option value="18_24">18–24</option>
            <option value="25_39">25–39</option>
            <option value="40_59">40–59</option>
            <option value="60_PLUS">60+</option>
            <option value="UNKNOWN">Unknown / Not provided</option>
          </select>
          <select
            aria-label="Sort customers"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as 'last_visit' | 'total_visits' | 'total_spent')}
            className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
          >
            <option value="last_visit">Sort by Most Recent Visit</option>
            <option value="total_visits">Sort by Total Visits</option>
            <option value="total_spent">Sort by Total Spending</option>
          </select>
        </div>

        {showAdd && (
          <form onSubmit={handleCreateCustomer} className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 space-y-3">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <input
                type="text"
                required
                placeholder="Customer Full Name"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              />
              <input
                type="tel"
                required
                placeholder="Mobile (e.g. 9876543210)"
                value={newPhone}
                onChange={(e) => setNewPhone(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              />
              <select
                value={newAge}
                onChange={(e) => setNewAge(e.target.value as AgeGroup | '')}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                <option value="">Age Group (Optional)</option>
                <option value="UNDER_18">Under 18</option>
                <option value="18_24">18–24</option>
                <option value="25_39">25–39</option>
                <option value="40_59">40–59</option>
                <option value="60_PLUS">60+</option>
              </select>
            </div>
            <label className="flex items-start gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={newConsent}
                onChange={(e) => setNewConsent(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-slate-300 accent-slate-900"
              />
              <span>
                Customer explicitly consented to identifiable profile creation & purchase history storage (DPDP opt-in).
              </span>
            </label>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowAdd(false)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={!newConsent}
                className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
              >
                Save Consented Profile
              </button>
            </div>
          </form>
        )}
      </div>

      {/* Responsive Table */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-xs">
        <div tabIndex={0} role="region" aria-label="Consented Customer Table" className="overflow-x-auto max-w-full">
          <table className="w-full min-w-[680px] text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-[11px] uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-4 py-3 font-semibold">Customer</th>
                <th className="px-3 py-3 font-semibold">Mobile</th>
                <th className="px-3 py-3 font-semibold">Age Group</th>
                <th className="px-3 py-3 font-semibold">Loyalty Tier</th>
                <th className="px-3 py-3 text-right font-semibold">Visits</th>
                <th className="px-3 py-3 text-right font-semibold">Total Spend</th>
                <th className="px-3 py-3 text-right font-semibold">Avg Bill</th>
                <th className="px-3 py-3 font-semibold">Last Visit</th>
                <th className="px-4 py-3 text-right font-semibold">Profile</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={9} className="px-4 py-8 text-center text-slate-400">Loading customers...</td>
                </tr>
              ) : customers.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-8 text-center text-slate-400">
                    No consented customer profiles match the current filters.
                  </td>
                </tr>
              ) : (
                customers.map((c) => (
                  <tr key={c.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-semibold text-slate-900">{c.full_name}</td>
                    <td className="px-3 py-3 font-mono text-slate-600">{c.phone_display}</td>
                    <td className="px-3 py-3 text-slate-600">
                      {c.age_group ? AGE_LABELS[c.age_group] : <span className="text-slate-400">Not provided</span>}
                    </td>
                    <td className="px-3 py-3">
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700">
                        {c.loyalty_tier}
                      </span>
                    </td>
                    <td className="px-3 py-3 text-right font-semibold text-slate-900">{c.total_visits}</td>
                    <td className="px-3 py-3 text-right font-mono text-slate-900">{inrFmt.format(c.total_spent_inr)}</td>
                    <td className="px-3 py-3 text-right font-mono text-slate-600">{inrFmt.format(c.average_bill_inr)}</td>
                    <td className="px-3 py-3 text-slate-500">
                      {c.last_visit_at ? c.last_visit_at.slice(0, 10) : '—'}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => openProfile(c.id)}
                        className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                      >
                        <Eye className="h-3 w-3" />
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Customer Profile Modal Dialog */}
      <dialog
        ref={profileDialogRef}
        aria-labelledby="cust-profile-title"
        onClick={(e) => {
          const dlg = profileDialogRef.current;
          if (!dlg || e.target !== dlg) return;
          const r = dlg.getBoundingClientRect();
          if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dlg.close();
        }}
        className="m-auto w-[calc(100%-1.5rem)] max-w-2xl rounded-2xl border border-slate-200 bg-white p-0 text-slate-900 shadow-2xl"
      >
        <div className="flex max-h-[90dvh] flex-col overflow-hidden">
          <div className="flex shrink-0 items-center justify-between border-b border-slate-200 px-5 py-4">
          <div className="min-w-0">
            <h2 id="cust-profile-title" className="truncate text-base font-semibold text-slate-900">
              {selectedProfile ? selectedProfile.customer.full_name : 'Customer Profile'}
            </h2>
            {selectedProfile && (
              <p className="text-xs text-slate-500">
                {selectedProfile.customer.phone_display} • Consented {selectedProfile.customer.consent_updated_at.slice(0, 10)}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={() => profileDialogRef.current?.close()}
            aria-label="Close customer profile"
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto overscroll-contain p-5">
          {profileLoading || !selectedProfile ? (
            <div className="py-10 text-center text-xs text-slate-400">Loading customer profile...</div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[11px] text-slate-500">Total Visits</div>
                  <div className="mt-1 text-lg font-bold">{selectedProfile.customer.total_visits}</div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[11px] text-slate-500">Total Spent</div>
                  <div className="mt-1 text-lg font-bold">{inrFmt.format(selectedProfile.customer.total_spent_inr)}</div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[11px] text-slate-500">Avg Bill Value</div>
                  <div className="mt-1 text-lg font-bold">{inrFmt.format(selectedProfile.customer.average_bill_inr)}</div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[11px] text-slate-500">First / Last Visit</div>
                  <div className="mt-1 text-xs font-medium text-slate-800">
                    {selectedProfile.customer.first_visit_at?.slice(0, 10) || '—'} → {selectedProfile.customer.last_visit_at?.slice(0, 10) || '—'}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-600">
                    Frequently Ordered Items
                  </h3>
                  <div className="space-y-1.5">
                    {selectedProfile.frequent_items.length === 0 ? (
                      <p className="text-xs text-slate-400">No itemized purchases recorded yet.</p>
                    ) : (
                      selectedProfile.frequent_items.slice(0, 6).map((fi) => (
                        <div key={fi.item_name} className="flex justify-between rounded-lg border border-slate-100 px-3 py-1.5 text-xs">
                          <span className="truncate font-medium text-slate-800">{fi.item_name}</span>
                          <span className="shrink-0 text-slate-500">{fi.quantity}× • {inrFmt.format(fi.total_spent_inr)}</span>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                {/* Edit Profile */}
                <form onSubmit={handleSaveProfileUpdate} className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
                    <UserCheck className="h-3.5 w-3.5" />
                    Update Customer Details
                  </div>
                  <input
                    type="text"
                    required
                    value={editName}
                    onChange={(e) => setEditName(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <select
                    value={editAge}
                    onChange={(e) => setEditAge(e.target.value as AgeGroup | '')}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  >
                    <option value="">Unknown / Not provided</option>
                    <option value="UNDER_18">Under 18</option>
                    <option value="18_24">18–24</option>
                    <option value="25_39">25–39</option>
                    <option value="40_59">40–59</option>
                    <option value="60_PLUS">60+</option>
                  </select>
                  <button
                    type="submit"
                    className="w-full rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    Save Changes
                  </button>
                </form>
              </div>

              {/* Purchase History */}
              <div>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-600">
                  Complete Bill & Purchase History ({selectedProfile.bills.length})
                </h3>
                <div className="space-y-2 max-h-56 overflow-y-auto">
                  {selectedProfile.bills.map((b) => (
                    <div key={b.id} className="rounded-lg border border-slate-200 p-3 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-slate-900">{b.bill_number}</span>
                        <span className="text-slate-500">{b.closed_at.slice(0, 16).replace('T', ' ')}</span>
                        <span className="font-mono font-bold text-slate-900">{inrFmt.format(b.net_inr - b.refund_inr)}</span>
                      </div>
                      <div className="mt-1 text-[11px] text-slate-600">
                        {b.items.map((it) => `${it.quantity}× ${it.item_name}`).join(', ')}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Consent Withdrawal & DPDP Anonymization */}
              <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-3.5 space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-rose-900">
                  <ShieldOff className="h-4 w-4 text-rose-700" />
                  Consent Withdrawal & PII Anonymization
                </div>
                <p className="text-[11px] text-rose-800">
                  Withdraw profiling consent, anonymize personal name/phone/age group, and unlink identifiable bills while
                  retaining aggregated non-PII financial accounting records as required.
                </p>
                <div className="flex flex-col gap-2 sm:flex-row">
                  <input
                    type="text"
                    value={withdrawReason}
                    onChange={(e) => setWithdrawReason(e.target.value)}
                    className="min-w-0 flex-1 rounded-lg border border-rose-300 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    onClick={handleWithdrawConsent}
                    className="shrink-0 rounded-lg bg-rose-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-800"
                  >
                    Withdraw Consent & Anonymize
                  </button>
                </div>
              </div>
            </>
          )}
          </div>
        </div>
      </dialog>
    </div>
  );
}
