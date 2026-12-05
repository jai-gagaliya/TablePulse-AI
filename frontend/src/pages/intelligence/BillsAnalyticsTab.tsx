import React, { useEffect, useRef, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Eye, Info, RotateCcw, Search, X } from 'lucide-react';
import { api } from '../../api/client';
import type { IntelBill, IntelDataScope, IntelPeriod, PurchaseAnalyticsData } from '../../types';

const inrFmt = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 });

export function BillsAnalyticsTab({
  data,
  period,
  startDate,
  endDate,
  dataScope,
  selectedCategory,
  onCategoryChange,
  onDataUpdated,
}: {
  data: PurchaseAnalyticsData;
  period: IntelPeriod;
  startDate: string;
  endDate: string;
  dataScope: IntelDataScope;
  selectedCategory: string;
  onCategoryChange: (cat: string) => void;
  onDataUpdated: () => Promise<void>;
}) {
  const [seriesScale, setSeriesScale] = useState<'daily' | 'weekly' | 'monthly'>('daily');
  const [bills, setBills] = useState<IntelBill[]>([]);
  const [billSearch, setBillSearch] = useState('');
  const [payFilter, setPayFilter] = useState('');
  const [selectedBill, setSelectedBill] = useState<IntelBill | null>(null);
  const [refundAmount, setRefundAmount] = useState('');
  const [refundReason, setRefundReason] = useState('Customer billing adjustment');
  const [refundErr, setRefundErr] = useState<string | null>(null);
  const billDialogRef = useRef<HTMLDialogElement | null>(null);

  const loadBills = async () => {
    const res = await api.listBills({
      period,
      start_date: period === 'custom' ? startDate : undefined,
      end_date: period === 'custom' ? endDate : undefined,
      category: selectedCategory || undefined,
      search: billSearch.trim() || undefined,
      payment_status: payFilter || undefined,
      data_scope: dataScope,
      limit: 100,
    });
    setBills(res.items);
  };

  useEffect(() => {
    void loadBills();
  }, [period, startDate, endDate, selectedCategory, billSearch, payFilter, dataScope]);

  const openBillModal = (b: IntelBill) => {
    setSelectedBill(b);
    setRefundErr(null);
    setRefundAmount('');
    const dlg = billDialogRef.current;
    if (dlg && !dlg.open) dlg.showModal();
  };

  const handleApplyRefund = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedBill) return;
    setRefundErr(null);
    try {
      const upd = await api.refundBill(selectedBill.id, Number(refundAmount), refundReason);
      setSelectedBill(upd);
      setRefundAmount('');
      await loadBills();
      await onDataUpdated();
    } catch (err: unknown) {
      setRefundErr(err instanceof Error ? err.message : 'Unable to apply refund');
    }
  };

  const fin = data.financials;
  const prod = data.products;
  const chartData = data.revenue_series[seriesScale];

  return (
    <div className="space-y-6">
      {/* Financial Breakdown Cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
          <div className="text-[11px] font-medium text-slate-500">Gross Sales</div>
          <div className="mt-1 font-mono text-base font-bold text-slate-900">{inrFmt.format(fin.gross_sales_inr)}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
          <div className="text-[11px] font-medium text-slate-500">Discounts</div>
          <div className="mt-1 font-mono text-base font-bold text-amber-700">−{inrFmt.format(fin.discounts_inr)}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
          <div className="text-[11px] font-medium text-slate-500">Taxes Collected</div>
          <div className="mt-1 font-mono text-base font-bold text-slate-900">+{inrFmt.format(fin.taxes_inr)}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
          <div className="text-[11px] font-medium text-slate-500">Refunds</div>
          <div className="mt-1 font-mono text-base font-bold text-rose-700">−{inrFmt.format(fin.refunds_inr)}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-emerald-50/70 p-3.5 shadow-xs">
          <div className="text-[11px] font-semibold text-emerald-800">Net Revenue</div>
          <div className="mt-1 font-mono text-base font-bold text-emerald-950">{inrFmt.format(fin.net_revenue_inr)}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
          <div className="text-[11px] font-medium text-slate-500">Min / Avg / Max Bill</div>
          <div className="mt-1 text-xs font-semibold text-slate-900">
            ₹{fin.lowest_bill_inr.toFixed(0)} / ₹{fin.average_bill_inr.toFixed(0)} / ₹{fin.highest_bill_inr.toFixed(0)}
          </div>
          <div className="text-[10px] text-slate-500">{prod.avg_items_per_bill} avg items/bill</div>
        </div>
      </div>

      <p className="flex items-start gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs text-slate-600">
        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
        {data.financial_note}
      </p>

      {/* Revenue Chart + Product Analytics */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Sales & Revenue Trend</h2>
              <p className="text-xs text-slate-500">{fin.bill_count} matching bill(s)</p>
            </div>
            <div className="inline-flex rounded-lg border border-slate-200 p-0.5 text-xs">
              {(['daily', 'weekly', 'monthly'] as const).map((sc) => (
                <button
                  key={sc}
                  type="button"
                  onClick={() => setSeriesScale(sc)}
                  className={`rounded-md px-2.5 py-1 capitalize font-medium ${
                    seriesScale === sc ? 'bg-slate-900 text-white' : 'text-slate-600'
                  }`}
                >
                  {sc}
                </button>
              ))}
            </div>
          </div>
          <div className="mt-4 h-56">
            {chartData.length === 0 ? (
              <div className="flex h-full items-center justify-center text-xs text-slate-400">No sales in window.</div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 10 }} />
                  <Tooltip formatter={(val: number) => inrFmt.format(Number(val))} />
                  <Bar dataKey="revenue_inr" name="Net Revenue (₹)" fill="#0f172a" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </section>

        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-900">Item & Category Breakdown</h2>
            <select
              aria-label="Filter category"
              value={selectedCategory}
              onChange={(e) => onCategoryChange(e.target.value)}
              className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
            >
              <option value="">All Categories</option>
              {data.available_categories.map((cat) => (
                <option key={cat} value={cat}>{cat}</option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Most Ordered</div>
              <div className="space-y-1 max-h-44 overflow-y-auto">
                {prod.most_ordered_items.slice(0, 6).map((it) => (
                  <div key={it.item_name} className="flex justify-between rounded border border-slate-100 px-2.5 py-1 text-xs">
                    <span className="truncate font-medium">{it.item_name}</span>
                    <span className="shrink-0 font-mono text-slate-600">{it.quantity} ({inrFmt.format(it.revenue_inr)})</span>
                  </div>
                ))}
              </div>
            </div>
            <div>
              <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Least Ordered</div>
              <div className="space-y-1 max-h-44 overflow-y-auto">
                {prod.least_ordered_items.slice(0, 6).map((it) => (
                  <div key={it.item_name} className="flex justify-between rounded border border-slate-100 px-2.5 py-1 text-xs">
                    <span className="truncate font-medium">{it.item_name}</span>
                    <span className="shrink-0 font-mono text-slate-500">{it.quantity} ({inrFmt.format(it.revenue_inr)})</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>
      </div>

      {/* Searchable Bill History */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">Searchable Bill History</h2>
          <div className="flex flex-wrap gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                type="search"
                placeholder="Bill #, item, customer, table..."
                value={billSearch}
                onChange={(e) => setBillSearch(e.target.value)}
                className="rounded-lg border border-slate-300 py-1.5 pl-8 pr-2.5 text-xs"
              />
            </div>
            <select
              aria-label="Filter payment status"
              value={payFilter}
              onChange={(e) => setPayFilter(e.target.value)}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            >
              <option value="">All Statuses</option>
              <option value="PAID">Paid</option>
              <option value="PARTIAL_REFUND">Partial Refund</option>
              <option value="REFUNDED">Refunded</option>
            </select>
          </div>
        </div>

        <div tabIndex={0} role="region" aria-label="Bill History Table" className="overflow-x-auto max-w-full">
          <table className="w-full min-w-[700px] text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-[11px] uppercase text-slate-500">
              <tr>
                <th className="px-3 py-2.5 font-semibold">Bill #</th>
                <th className="px-3 py-2.5 font-semibold">Date & Time</th>
                <th className="px-3 py-2.5 font-semibold">Items</th>
                <th className="px-3 py-2.5 font-semibold">Customer</th>
                <th className="px-3 py-2.5 font-semibold">Payment</th>
                <th className="px-3 py-2.5 text-right font-semibold">Total</th>
                <th className="px-3 py-2.5 text-right font-semibold">Inspect</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {bills.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-slate-400">No bills match the current filters.</td>
                </tr>
              ) : (
                bills.map((b) => (
                  <tr key={b.id} className="hover:bg-slate-50">
                    <td className="px-3 py-2.5 font-mono font-semibold text-slate-900">{b.bill_number}</td>
                    <td className="px-3 py-2.5 text-slate-600">{b.closed_at.slice(0, 16).replace('T', ' ')}</td>
                    <td className="px-3 py-2.5 max-w-[220px] truncate text-slate-600">
                      {b.items.map((it) => `${it.quantity}× ${it.item_name}`).join(', ')}
                    </td>
                    <td className="px-3 py-2.5">
                      {b.customer_name ? (
                        <span className="font-medium text-slate-900">{b.customer_name}</span>
                      ) : (
                        <span className="text-slate-400">Anonymous</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700">
                        {b.payment_method} • {b.payment_status}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono font-semibold text-slate-900">
                      {inrFmt.format(b.net_inr - b.refund_inr)}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <button
                        type="button"
                        onClick={() => openBillModal(b)}
                        className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                      >
                        <Eye className="h-3 w-3" />
                        Open
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Individual Bill Detail & Refund Modal */}
      <dialog
        ref={billDialogRef}
        aria-labelledby="bill-detail-title"
        onClick={(e) => {
          const dlg = billDialogRef.current;
          if (!dlg || e.target !== dlg) return;
          const r = dlg.getBoundingClientRect();
          if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dlg.close();
        }}
        className="m-auto w-[calc(100%-1.5rem)] max-w-lg rounded-2xl border border-slate-200 bg-white p-0 text-slate-900 shadow-2xl"
      >
        <div className="flex max-h-[90dvh] flex-col overflow-hidden">
          <div className="flex shrink-0 items-center justify-between border-b border-slate-200 px-5 py-4">
          <div>
            <h2 id="bill-detail-title" className="text-base font-semibold text-slate-900">
              {selectedBill ? `Bill ${selectedBill.bill_number}` : 'Bill Detail'}
            </h2>
            {selectedBill && (
              <p className="text-xs text-slate-500">
                {selectedBill.closed_at.slice(0, 19).replace('T', ' ')} • {selectedBill.pos_source}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={() => billDialogRef.current?.close()}
            aria-label="Close bill detail"
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {selectedBill && (
          <div className="flex-1 space-y-4 overflow-y-auto overscroll-contain p-5 text-xs">
            <div className="flex flex-wrap justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div>
                <div className="text-slate-500">Customer</div>
                <div className="font-semibold text-slate-900">
                  {selectedBill.customer_name || 'Anonymous Guest'}
                </div>
              </div>
              <div>
                <div className="text-slate-500">Table</div>
                <div className="font-semibold text-slate-900">{selectedBill.table_number || '—'}</div>
              </div>
              <div>
                <div className="text-slate-500">Status</div>
                <div className="font-semibold text-slate-900">{selectedBill.payment_status}</div>
              </div>
            </div>

            <div className="space-y-1.5">
              {selectedBill.items.map((it) => (
                <div key={it.id} className="flex justify-between rounded border border-slate-100 px-3 py-1.5">
                  <span>{it.quantity}× {it.item_name} <span className="text-slate-400">({it.category})</span></span>
                  <span className="font-mono font-medium">{inrFmt.format(it.line_total_inr)}</span>
                </div>
              ))}
            </div>

            <div className="space-y-1 rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="flex justify-between"><span>Gross</span><span>{inrFmt.format(selectedBill.gross_inr)}</span></div>
              <div className="flex justify-between text-amber-700"><span>Discount</span><span>−{inrFmt.format(selectedBill.discount_inr)}</span></div>
              <div className="flex justify-between"><span>Tax</span><span>+{inrFmt.format(selectedBill.tax_inr)}</span></div>
              <div className="flex justify-between text-rose-700"><span>Refunded</span><span>−{inrFmt.format(selectedBill.refund_inr)}</span></div>
              <div className="flex justify-between border-t border-slate-200 pt-1 font-bold text-slate-900">
                <span>Net Collected</span><span>{inrFmt.format(selectedBill.net_inr - selectedBill.refund_inr)}</span>
              </div>
            </div>

            {selectedBill.net_inr - selectedBill.refund_inr > 0 && (
              <form onSubmit={handleApplyRefund} className="rounded-xl border border-slate-200 p-3 space-y-2">
                <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                  <RotateCcw className="h-3.5 w-3.5" />
                  Record Refund
                </div>
                {refundErr && <div className="text-rose-700">{refundErr}</div>}
                <div className="flex flex-col gap-2 sm:flex-row">
                  <input
                    type="number"
                    required
                    min={1}
                    max={selectedBill.net_inr - selectedBill.refund_inr}
                    step="0.01"
                    placeholder="Refund ₹"
                    value={refundAmount}
                    onChange={(e) => setRefundAmount(e.target.value)}
                    className="w-28 rounded-lg border border-slate-300 px-2.5 py-1.5"
                  />
                  <input
                    type="text"
                    value={refundReason}
                    onChange={(e) => setRefundReason(e.target.value)}
                    className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2.5 py-1.5"
                  />
                  <button
                    type="submit"
                    className="rounded-lg bg-rose-700 px-3 py-1.5 font-semibold text-white hover:bg-rose-800"
                  >
                    Apply Refund
                  </button>
                </div>
              </form>
            )}
          </div>
          )}
        </div>
      </dialog>
    </div>
  );
}
