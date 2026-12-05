import React, { useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Award, Clock, Info, Save, TrendingDown } from 'lucide-react';
import { api } from '../../api/client';
import type { LoyaltyAnalyticsData, LoyaltyConfig } from '../../types';

const inrFmt = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 });

export function CustomerLoyaltyTab({
  data,
  onConfigUpdated,
}: {
  data: LoyaltyAnalyticsData;
  onConfigUpdated: () => Promise<void>;
}) {
  const [cfg, setCfg] = useState<LoyaltyConfig>(data.loyalty_config);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const hist = data.historical_summary;
  const per = data.period_summary;

  const bucketChartData = [
    { label: '1 Visit (New)', count: hist.customers_1_visit },
    { label: '2–3 Visits', count: hist.customers_2_3_visits },
    { label: '4–6 Visits', count: hist.customers_4_6_visits },
    { label: '> 6 Visits', count: hist.customers_over_6_visits },
  ];

  const handleSaveThresholds = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setMsg(null);
    setErr(null);
    try {
      await api.updateLoyaltyConfig(cfg);
      setMsg('Loyalty classification thresholds saved and recalculated.');
      await onConfigUpdated();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : 'Unable to save thresholds');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Period vs Historical Summary */}
      <div className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500">Active in Selected Period</div>
          <div className="mt-2 text-2xl font-bold text-slate-900">{per.active_identified_customers}</div>
          <div className="mt-1 text-[11px] text-slate-500">
            {per.new_identified_customers} new • {per.returning_identified_customers} returning ({per.repeat_visit_pct}% repeat)
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500">Historical Identified Total</div>
          <div className="mt-2 text-2xl font-bold text-slate-900">{hist.total_identified_customers}</div>
          <div className="mt-1 text-[11px] text-slate-500">
            Lifetime repeat rate: {hist.repeat_visit_pct}%
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500">Avg Visits / Avg Spend</div>
          <div className="mt-2 text-2xl font-bold text-slate-900">{hist.avg_visits_per_customer}</div>
          <div className="mt-1 text-[11px] text-slate-500">
            Avg lifetime spend {inrFmt.format(hist.avg_spending_per_customer_inr)} per customer
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500">Avg Time Between Visits</div>
          <div className="mt-2 flex items-baseline gap-1.5 text-2xl font-bold text-slate-900">
            {hist.avg_days_between_visits !== null ? `${hist.avg_days_between_visits}d` : '—'}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {data.not_returned_recently_count} returning guests unseen ≥ {data.loyalty_config.dormant_days}d
          </div>
        </div>
      </div>

      {/* Visit Buckets Chart + Configurable Thresholds */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <Award className="h-4 w-4 text-slate-600" />
            Historical Customer Visit Frequency Breakdown
          </h2>
          <p className="text-xs text-slate-500">Exact customer distribution by recorded visits</p>
          <div className="mt-4 h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={bucketChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 10 }} allowDecimals={false} />
                <Tooltip />
                <Bar dataKey="count" name="Customers" fill="#0f172a" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4 text-center text-xs">
            {(['New', 'Occasional', 'Regular', 'Frequent'] as const).map((tier) => (
              <div key={tier} className="rounded-lg border border-slate-200 bg-slate-50 p-2">
                <div className="font-semibold text-slate-900">{tier}</div>
                <div className="text-lg font-bold text-slate-900">{hist.tier_distribution[tier] ?? 0}</div>
                <div className="text-[10px] text-slate-500">{data.threshold_descriptions[tier]}</div>
              </div>
            ))}
          </div>
        </section>

        {/* Configurable Classification Thresholds */}
        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Configurable Loyalty Thresholds</h2>
            <p className="text-xs text-slate-500">
              Adjust minimum visit counts for tiering. Categories reflect visit counts only.
            </p>
          </div>
          {msg && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">{msg}</div>}
          {err && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">{err}</div>}
          <form onSubmit={handleSaveThresholds} className="grid grid-cols-2 gap-3 text-xs">
            <div>
              <label htmlFor="loy-occ" className="block font-medium text-slate-700">Occasional Min Visits</label>
              <input
                id="loy-occ"
                type="number"
                min={2}
                max={10}
                value={cfg.occasional_min}
                onChange={(e) => setCfg({ ...cfg, occasional_min: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5"
              />
            </div>
            <div>
              <label htmlFor="loy-reg" className="block font-medium text-slate-700">Regular Min Visits</label>
              <input
                id="loy-reg"
                type="number"
                min={3}
                max={20}
                value={cfg.regular_min}
                onChange={(e) => setCfg({ ...cfg, regular_min: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5"
              />
            </div>
            <div>
              <label htmlFor="loy-freq" className="block font-medium text-slate-700">Frequent Min Visits</label>
              <input
                id="loy-freq"
                type="number"
                min={5}
                max={50}
                value={cfg.frequent_min}
                onChange={(e) => setCfg({ ...cfg, frequent_min: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5"
              />
            </div>
            <div>
              <label htmlFor="loy-dormant" className="block font-medium text-slate-700">Unseen Window (Days)</label>
              <input
                id="loy-dormant"
                type="number"
                min={14}
                max={365}
                value={cfg.dormant_days}
                onChange={(e) => setCfg({ ...cfg, dormant_days: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5"
              />
            </div>
            <div className="col-span-2 flex justify-end">
              <button
                type="submit"
                disabled={saving}
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 font-semibold text-white hover:bg-slate-800"
              >
                <Save className="h-3.5 w-3.5" />
                Save Thresholds
              </button>
            </div>
          </form>
          <p className="flex items-start gap-1.5 text-[11px] text-slate-500">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
            {data.methodology_note}
          </p>
        </section>
      </div>

      {/* Returning Top Items + Unseen Returning Guests + Declining Visit Cadence */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <h3 className="text-sm font-semibold text-slate-900">Top Items Among Returning Guests</h3>
          <p className="text-xs text-slate-500">Ordered by customers with ≥ 2 visits</p>
          <div className="mt-3 space-y-2">
            {data.returning_customer_top_items.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">No returning guest item history in period.</p>
            ) : (
              data.returning_customer_top_items.slice(0, 8).map((it) => (
                <div key={it.item_name} className="flex justify-between rounded-lg border border-slate-100 px-3 py-1.5 text-xs">
                  <span className="truncate font-medium text-slate-800">{it.item_name}</span>
                  <span className="shrink-0 font-mono text-slate-600">{it.quantity}×</span>
                </div>
              ))
            )}
          </div>
        </section>

        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <Clock className="h-4 w-4 text-amber-600" />
            Not Returned Recently ({data.not_returned_recently_count})
          </h3>
          <p className="text-xs text-slate-500">Repeat customers unseen for ≥ {data.loyalty_config.dormant_days} days</p>
          <div className="mt-3 space-y-2 max-h-64 overflow-y-auto">
            {data.not_returned_recently.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">No returning customers beyond unseen window.</p>
            ) : (
              data.not_returned_recently.map((c) => (
                <div key={c.customer_id} className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 px-3 py-2 text-xs">
                  <div className="min-w-0">
                    <div className="truncate font-semibold text-slate-900">{c.full_name}</div>
                    <div className="text-[11px] text-slate-500">{c.total_visits} visits • {c.loyalty_tier}</div>
                  </div>
                  <span className="shrink-0 rounded-full bg-amber-50 px-2 py-0.5 font-mono text-[11px] font-medium text-amber-800">
                    {c.days_since_last_visit}d ago
                  </span>
                </div>
              ))
            )}
          </div>
        </section>

        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <TrendingDown className="h-4 w-4 text-rose-600" />
            Declining Visit Cadence ({data.declining_frequency_count})
          </h3>
          <p className="text-xs text-slate-500">Current gap ≥ 1.8× customer&apos;s historical visit interval</p>
          <div className="mt-3 space-y-2 max-h-64 overflow-y-auto">
            {data.declining_frequency_customers.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">No significant cadence drops detected.</p>
            ) : (
              data.declining_frequency_customers.map((c) => (
                <div key={c.customer_id} className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 px-3 py-2 text-xs">
                  <div className="min-w-0">
                    <div className="truncate font-semibold text-slate-900">{c.full_name}</div>
                    <div className="text-[11px] text-slate-500">Usual avg {c.historical_avg_gap_days}d gap</div>
                  </div>
                  <span className="shrink-0 rounded-full bg-rose-50 px-2 py-0.5 font-mono text-[11px] font-medium text-rose-700">
                    {c.days_since_last_visit}d gap
                  </span>
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
