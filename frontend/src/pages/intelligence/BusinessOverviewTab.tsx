import { useState } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Info, IndianRupee, Receipt, Repeat, ShieldAlert, TrendingUp, UserCheck, Users } from 'lucide-react';
import type { BusinessOverviewData } from '../../types';

const inrFmt = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 });
const inrExactFmt = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 });

const AGE_COLORS = ['#6366f1', '#3b82f6', '#0ea5e9', '#14b8a6', '#8b5cf6'];

export function BusinessOverviewTab({ data }: { data: BusinessOverviewData }) {
  const [trendMode, setTrendMode] = useState<'daily' | 'weekly'>('daily');
  const [ageDenominator, setAgeDenominator] = useState<'customers' | 'transactions'>('customers');

  const fin = data.financial_metrics;
  const cust = data.customer_metrics;
  const ageBlock =
    ageDenominator === 'customers'
      ? data.age_demographics.by_unique_active_customers
      : data.age_demographics.by_transactions;

  const trendSeries = trendMode === 'daily' ? data.trends.daily_revenue : data.trends.weekly_revenue;
  const xKey = trendMode === 'daily' ? 'date' : 'week';

  return (
    <div className="space-y-6">
      {/* KPI Cards Grid */}
      <div className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2 lg:grid-cols-4">
        <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Net Revenue</span>
            <IndianRupee className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="mt-2 truncate text-2xl font-bold text-slate-900">{inrExactFmt.format(fin.net_revenue_inr)}</div>
          <div className="mt-1 truncate text-[11px] text-slate-500">
            Gross {inrFmt.format(fin.gross_sales_inr)} • Tax {inrFmt.format(fin.taxes_inr)} • Refunds {inrFmt.format(fin.refunds_inr)}
          </div>
        </div>

        <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Bills & Average Bill</span>
            <Receipt className="h-4 w-4 text-blue-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-2xl font-bold text-slate-900">{fin.bill_count}</span>
            <span className="text-xs text-slate-500">bills</span>
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            Avg bill {inrExactFmt.format(fin.average_bill_inr)} • High {inrFmt.format(fin.highest_bill_inr)}
          </div>
        </div>

        <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Identified Customers</span>
            <UserCheck className="h-4 w-4 text-indigo-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-2xl font-bold text-slate-900">{cust.active_identified_customers}</span>
            <span className="text-xs text-slate-500">active in period</span>
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {cust.new_identified_customers} new • {cust.returning_identified_customers} returning ({cust.total_identified_customers_historical} total DB)
          </div>
        </div>

        <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Anonymous & Repeat Rate</span>
            <Repeat className="h-4 w-4 text-amber-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-2xl font-bold text-slate-900">{cust.repeat_visit_pct}%</span>
            <span className="text-xs text-slate-500">repeat rate</span>
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {cust.anonymous_transactions} anonymous bills • Avg {inrFmt.format(cust.avg_spending_per_identified_customer_inr)}/cust
          </div>
        </div>
      </div>

      {/* Revenue Trends + Age Demographics */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                <TrendingUp className="h-4 w-4 text-slate-600" />
                Revenue Trend
              </h2>
              <p className="text-xs text-slate-500">Net collected revenue across recorded bills</p>
            </div>
            <div className="inline-flex rounded-lg border border-slate-200 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setTrendMode('daily')}
                className={`rounded-md px-2.5 py-1 font-medium ${trendMode === 'daily' ? 'bg-slate-900 text-white' : 'text-slate-600'}`}
              >
                Daily
              </button>
              <button
                type="button"
                onClick={() => setTrendMode('weekly')}
                className={`rounded-md px-2.5 py-1 font-medium ${trendMode === 'weekly' ? 'bg-slate-900 text-white' : 'text-slate-600'}`}
              >
                Weekly
              </button>
            </div>
          </div>

          <div className="mt-4 h-60 sm:h-64">
            {trendSeries.length === 0 ? (
              <div className="flex h-full items-center justify-center text-xs text-slate-400">
                No bills recorded in this reporting period.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={trendSeries}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey={xKey} tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 10 }} />
                  <Tooltip formatter={(val: number) => inrExactFmt.format(Number(val))} />
                  <Area type="monotone" dataKey="revenue_inr" name="Net Revenue (₹)" stroke="#0f172a" fill="#e2e8f0" strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>
        </section>

        {/* Age Demographics Card */}
        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                <Users className="h-4 w-4 text-slate-600" />
                Voluntary Age Demographics
              </h2>
              <p className="text-xs text-slate-500">
                {ageBlock.known_total} known • {ageBlock.unknown_count} unknown / not provided (never CV-estimated)
              </p>
            </div>
            <div className="inline-flex rounded-lg border border-slate-200 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setAgeDenominator('customers')}
                className={`rounded-md px-2.5 py-1 font-medium ${ageDenominator === 'customers' ? 'bg-slate-900 text-white' : 'text-slate-600'}`}
              >
                Unique Customers
              </button>
              <button
                type="button"
                onClick={() => setAgeDenominator('transactions')}
                className={`rounded-md px-2.5 py-1 font-medium ${ageDenominator === 'transactions' ? 'bg-slate-900 text-white' : 'text-slate-600'}`}
              >
                Transactions
              </button>
            </div>
          </div>

          <div className="mt-4 h-48">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={ageBlock.buckets}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 10 }} allowDecimals={false} />
                <Tooltip
                  formatter={(val: number, _n, props) => [`${val} (${props?.payload?.pct_of_known ?? 0}% of known)`, 'Count']}
                />
                <Bar dataKey="count" name="Known Count" radius={[4, 4, 0, 0]}>
                  {ageBlock.buckets.map((b, i) => (
                    <Cell key={b.code} fill={AGE_COLORS[i % AGE_COLORS.length]} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
            <span className="font-medium text-slate-700">Unknown / Not Provided (Excluded from %)</span>
            <span className="font-mono font-semibold text-slate-900">{ageBlock.unknown_count} records</span>
          </div>
          <p className="mt-2 flex items-start gap-1.5 text-[11px] text-slate-500">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
            {ageBlock.note}
          </p>
        </section>
      </div>

      {/* Popular Items + Categories + TablePulse Operations Integration */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
          <h2 className="text-sm font-semibold text-slate-900">Top Selling Dishes</h2>
          <p className="text-xs text-slate-500">By quantity ordered in period</p>
          <div className="mt-3 space-y-2">
            {data.product_metrics.top_items.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">No items ordered in this period.</p>
            ) : (
              data.product_metrics.top_items.slice(0, 7).map((it) => (
                <div key={it.item_name} className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 px-3 py-2 text-xs">
                  <div className="min-w-0">
                    <div className="truncate font-medium text-slate-900">{it.item_name}</div>
                    <div className="text-[11px] text-slate-500">{it.category}</div>
                  </div>
                  <div className="shrink-0 text-right">
                    <div className="font-semibold text-slate-900">{it.quantity} sold</div>
                    <div className="text-[11px] text-slate-500">{inrFmt.format(it.revenue_inr)}</div>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
          <h2 className="text-sm font-semibold text-slate-900">Category Performance</h2>
          <p className="text-xs text-slate-500">Revenue contribution across food categories</p>
          <div className="mt-3 space-y-2.5">
            {data.product_metrics.top_categories.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">No category data available.</p>
            ) : (
              data.product_metrics.top_categories.map((cat) => {
                const maxRev = Math.max(1, data.product_metrics.top_categories[0]?.revenue_inr || 1);
                const wPct = Math.round((cat.revenue_inr / maxRev) * 100);
                return (
                  <div key={cat.category} className="space-y-1 text-xs">
                    <div className="flex justify-between gap-2">
                      <span className="truncate font-medium text-slate-800">{cat.category}</span>
                      <span className="shrink-0 font-mono text-slate-700">{inrFmt.format(cat.revenue_inr)} ({cat.quantity})</span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div className="h-full rounded-full bg-slate-900" style={{ width: `${wPct}%` }} />
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </section>

        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
          <h2 className="text-sm font-semibold text-slate-900">Hourly Revenue vs Table Traffic</h2>
          <p className="text-xs text-slate-500">
            Floor occupancy ({data.table_operations_integration.total_seating_capacity} seats) alongside bill activity
          </p>
          <div className="mt-3 h-48">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.table_operations_integration.hourly_combined.filter((h) => Number(h.hour.slice(0, 2)) >= 10)}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="hour" tick={{ fontSize: 9 }} interval={2} />
                <YAxis tick={{ fontSize: 10 }} />
                <Tooltip />
                <Bar dataKey="bills" name="Bills Closed" fill="#0f172a" radius={[3, 3, 0, 0]} />
                <Bar dataKey="occupancy_sessions" name="CV Table Sessions" fill="#3b82f6" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="mt-2 flex items-start gap-1.5 text-[11px] text-slate-500">
            <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
            {data.table_operations_integration.note}
          </p>
        </section>
      </div>
    </div>
  );
}
