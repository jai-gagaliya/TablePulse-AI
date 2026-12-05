import { useEffect, useState } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../api/client';
import type { AnalyticsData } from '../types';

export function AnalyticsPage() {
  const [period, setPeriod] = useState<'daily' | 'weekly' | 'monthly'>('daily');
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .getAnalytics(period)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Unable to load operational analytics');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [period]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">Operational Analytics</h1>
          <p className="text-xs text-slate-500">
            Computed directly from stored occupancy sessions and waitlist records.
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-slate-200 bg-white p-1 text-xs">
          {(['daily', 'weekly', 'monthly'] as const).map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => setPeriod(p)}
              className={`rounded-md px-3 py-1.5 font-medium capitalize ${
                period === p ? 'bg-slate-900 text-white' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {p}
            </button>
          ))}
        </div>
      </div>

      {error ? (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          {error}
        </div>
      ) : loading || !data ? (
        <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
          Calculating analytics from database...
        </div>
      ) : (
        <>
          <div className="rounded-lg border border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-600">
            {data.data_note}
          </div>

          <div className="grid grid-cols-1 min-[400px]:grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
            <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
              <div className="text-xs font-medium text-slate-500">Overall Occupancy</div>
              <div className="mt-2 text-2xl font-semibold text-slate-900">{data.overall_occupancy_pct}%</div>
            </div>
            <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
              <div className="text-xs font-medium text-slate-500">Avg Occupancy Duration</div>
              <div className="mt-2 text-2xl font-semibold text-slate-900">
                {data.avg_occupancy_duration_minutes} min
              </div>
            </div>
            <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
              <div className="text-xs font-medium text-slate-500">Avg Customer Wait</div>
              <div className="mt-2 text-2xl font-semibold text-slate-900">{data.avg_wait_time_minutes} min</div>
            </div>
            <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
              <div className="text-xs font-medium text-slate-500">Customers Served</div>
              <div className="mt-2 text-2xl font-semibold text-slate-900">
                {data.customers_served}
                <span className="ml-2 text-xs font-normal text-slate-400">({data.total_sessions} sessions)</span>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-5 sm:gap-6 lg:grid-cols-2">
            <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
              <h2 className="text-sm font-semibold text-slate-900">Peak Restaurant Hours</h2>
              <p className="text-xs text-slate-500">Seated guests & table sessions by hour of day</p>
              <div className="mt-4 h-60 sm:h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.peak_hours}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="hour" tick={{ fontSize: 10 }} interval={2} />
                    <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                    <Tooltip />
                    <Bar dataKey="guests" name="Guests" fill="#0f172a" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="sessions" name="Sessions" fill="#3b82f6" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>

            <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
              <h2 className="text-sm font-semibold text-slate-900">
                {period === 'daily' ? 'Hourly Turnover Trend' : 'Daily Turnover Trend'}
              </h2>
              <p className="text-xs text-slate-500">Guests served across the selected reporting window</p>
              <div className="mt-4 h-60 sm:h-64">
                {data.trend_series.length === 0 ? (
                  <div className="flex h-full items-center justify-center text-xs text-slate-400">
                    No trend data recorded yet in this window.
                  </div>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={data.trend_series}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                      <Tooltip />
                      <Area
                        type="monotone"
                        dataKey="guests"
                        name="Guests"
                        stroke="#2563eb"
                        fill="#dbeafe"
                        strokeWidth={2}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                )}
              </div>
            </section>
          </div>

          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <h2 className="text-sm font-semibold text-slate-900">Table Utilization</h2>
            <div className="mt-4 h-64">
              {data.table_utilization.length === 0 ? (
                <div className="flex h-full items-center justify-center text-xs text-slate-400">
                  No tables configured.
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.table_utilization}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="table_number" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} />
                    <Tooltip />
                    <Bar dataKey="occupied_minutes" name="Occupied Minutes" fill="#10b981" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
