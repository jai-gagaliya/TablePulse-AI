import { useCallback, useEffect, useState } from 'react';
import {
  Award,
  Database,
  LayoutGrid,
  PlugZap,
  ReceiptIndianRupee,
  RefreshCw,
  SlidersHorizontal,
  Trash2,
  Users,
} from 'lucide-react';
import { api } from '../api/client';
import type {
  BusinessOverviewData,
  DemoDatasetStatus,
  IntelDataScope,
  IntelPeriod,
  LoyaltyAnalyticsData,
  PurchaseAnalyticsData,
} from '../types';
import { BillsAnalyticsTab } from './intelligence/BillsAnalyticsTab';
import { BusinessOverviewTab } from './intelligence/BusinessOverviewTab';
import { CustomerDatabaseTab } from './intelligence/CustomerDatabaseTab';
import { CustomerLoyaltyTab } from './intelligence/CustomerLoyaltyTab';

type IntelSubTab = 'overview' | 'customers' | 'loyalty' | 'bills';

const PERIOD_OPTIONS: Array<{ value: IntelPeriod; label: string }> = [
  { value: 'today', label: 'Today' },
  { value: 'this_week', label: 'This Week' },
  { value: 'this_month', label: 'This Month' },
  { value: 'last_month', label: 'Last Month' },
  { value: 'last_3_months', label: 'Last 3 Months' },
  { value: 'last_6_months', label: 'Last 6 Months' },
  { value: 'this_year', label: 'This Year' },
  { value: 'custom', label: 'Custom Range' },
];

export function IntelligencePage() {
  const [subTab, setSubTab] = useState<IntelSubTab>('overview');
  const [period, setPeriod] = useState<IntelPeriod>('this_month');
  const [startDate, setStartDate] = useState(() => {
    const d = new Date();
    d.setDate(1);
    return d.toISOString().slice(0, 10);
  });
  const [endDate, setEndDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [dataScope, setDataScope] = useState<IntelDataScope>('auto');
  const [categoryFilter, setCategoryFilter] = useState('');

  const [overview, setOverview] = useState<BusinessOverviewData | null>(null);
  const [loyalty, setLoyalty] = useState<LoyaltyAnalyticsData | null>(null);
  const [purchase, setPurchase] = useState<PurchaseAnalyticsData | null>(null);
  const [demoStatus, setDemoStatus] = useState<DemoDatasetStatus | null>(null);
  const [posStatus, setPosStatus] = useState<{ connected: boolean; mode: string; notes: string } | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Demo Data Manager Controls
  const [demoPanelOpen, setDemoPanelOpen] = useState(false);
  const [demoSeed, setDemoSeed] = useState(42);
  const [demoCount, setDemoCount] = useState(650);
  const [demoMonths, setDemoMonths] = useState(4);
  const [demoConfirmReset, setDemoConfirmReset] = useState(false);
  const [demoBusy, setDemoBusy] = useState(false);
  const [demoNotice, setDemoNotice] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    if (period === 'custom' && (!startDate || !endDate || startDate > endDate)) {
      setError('Select a valid start and end date for custom reporting.');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const common = {
        period,
        start_date: period === 'custom' ? startDate : undefined,
        end_date: period === 'custom' ? endDate : undefined,
        data_scope: dataScope,
      };
      const [ovRes, loyRes, purRes, dStat, pStat] = await Promise.all([
        api.getIntelligenceOverview(common),
        api.getLoyaltyAnalytics(common),
        api.getPurchaseAnalytics({ ...common, category: categoryFilter || undefined }),
        api.getDemoDataStatus(),
        api.getPosStatus(),
      ]);
      setOverview(ovRes);
      setLoyalty(loyRes);
      setPurchase(purRes);
      setDemoStatus(dStat);
      setPosStatus(pStat);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Unable to load Intelligence analytics');
    } finally {
      setLoading(false);
    }
  }, [period, startDate, endDate, dataScope, categoryFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const isSimulated = Boolean(overview?.is_simulated);

  const handleGenerateDemo = async (regenerate: boolean) => {
    setDemoBusy(true);
    setDemoNotice(null);
    try {
      const res = await api.generateDemoData({
        seed: demoSeed,
        customer_count: demoCount,
        months: demoMonths,
        regenerate,
      });
      setDemoNotice(
        `Demo dataset ready: ${String(res.generated_customers ?? res.demo_customers ?? demoCount)} synthetic customers, ` +
          `${String(res.generated_total_bills ?? res.demo_bills ?? 'seeded')} bills (seed ${demoSeed}).`
      );
      setDataScope('demo');
      await loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to generate demo dataset');
    } finally {
      setDemoBusy(false);
    }
  };

  const handleResetDemo = async () => {
    if (!demoConfirmReset) return;
    setDemoBusy(true);
    setDemoNotice(null);
    try {
      const res = await api.resetDemoData(true);
      setDemoNotice(`Removed ${String(res.deleted_customers ?? 0)} simulated customers & ${String(res.deleted_bills ?? 0)} simulated bills. Genuine data untouched.`);
      setDemoConfirmReset(false);
      setDataScope('auto');
      await loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to reset demo dataset');
    } finally {
      setDemoBusy(false);
    }
  };

  const tabs: Array<{ id: IntelSubTab; label: string; icon: React.ComponentType<{ className?: string }> }> = [
    { id: 'overview', label: 'Business Overview', icon: LayoutGrid },
    { id: 'customers', label: 'Customer Database', icon: Users },
    { id: 'loyalty', label: 'Customer Loyalty', icon: Award },
    { id: 'bills', label: 'Bills & Purchase Analytics', icon: ReceiptIndianRupee },
  ];

  return (
    <div className="space-y-5">
      {/* Persistent Unobtrusive Simulated Data Banner */}
      {isSimulated && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-950"
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded bg-amber-200 px-2 py-0.5 text-[11px] font-bold tracking-wide text-amber-950">
              DEMO DATA — SIMULATED
            </span>
            <span>
              Viewing synthetic Indian restaurant transactions & customer profiles generated for demonstration.
              Strictly isolated from genuine records.
            </span>
          </div>
          <button
            type="button"
            onClick={() => setDataScope('genuine')}
            className="shrink-0 font-semibold underline hover:text-amber-800"
          >
            Switch to Genuine Data
          </button>
        </div>
      )}

      {/* Header & Unified Filters */}
      <div className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold tracking-tight text-slate-900">
                Customer & Business Intelligence
              </h1>
              {posStatus && (
                <span
                  title={posStatus.notes}
                  className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[10px] font-medium text-slate-600"
                >
                  <PlugZap className="h-3 w-3 text-slate-400" />
                  POS: Standby Ready (Not Connected)
                </span>
              )}
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Financial performance, consented customer intelligence, repeat-visit analytics, and purchase behavior.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setDemoPanelOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Database className="h-3.5 w-3.5" />
              Demo Dataset ({demoStatus?.demo_customers ?? 0})
            </button>
            <button
              type="button"
              onClick={() => void loadAll()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
          </div>
        </div>

        {/* Reporting Period & Scope Filters */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <SlidersHorizontal className="h-3.5 w-3.5 text-slate-400" />
            <select
              aria-label="Reporting period"
              value={period}
              onChange={(e) => setPeriod(e.target.value as IntelPeriod)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800"
            >
              {PERIOD_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>

            {period === 'custom' && (
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <input
                  type="date"
                  aria-label="Custom start date"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                  className="rounded-lg border border-slate-300 px-2 py-1 text-xs"
                />
                <span className="text-slate-400">to</span>
                <input
                  type="date"
                  aria-label="Custom end date"
                  value={endDate}
                  onChange={(e) => setEndDate(e.target.value)}
                  className="rounded-lg border border-slate-300 px-2 py-1 text-xs"
                />
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 text-xs">
            <label htmlFor="intel-data-scope" className="text-slate-500">Dataset:</label>
            <select
              id="intel-data-scope"
              value={dataScope}
              onChange={(e) => setDataScope(e.target.value as IntelDataScope)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800"
            >
              <option value="auto">Auto (Genuine first, Demo if seeded)</option>
              <option value="genuine">Genuine Transactions ({demoStatus?.genuine_bills ?? 0})</option>
              <option value="demo">Simulated Demo ({demoStatus?.demo_bills ?? 0})</option>
            </select>
          </div>
        </div>

        {/* Admin Demo Data Management Panel */}
        {demoPanelOpen && (
          <div className="rounded-xl border border-violet-200 bg-violet-50/70 p-4 space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="font-semibold text-slate-900">
                  Demo Dataset & Simulation Engine (Seeded Indian Restaurant Generator)
                </div>
                <div className="text-[11px] text-slate-600">
                  Genuine: {demoStatus?.genuine_customers ?? 0} customers, {demoStatus?.genuine_bills ?? 0} bills •
                  Simulated: {demoStatus?.demo_customers ?? 0} customers, {demoStatus?.demo_bills ?? 0} bills,{' '}
                  {demoStatus?.demo_bill_items ?? 0} items
                </div>
              </div>
            </div>

            {demoNotice && (
              <div className="rounded-lg border border-violet-300 bg-white px-3 py-2 text-xs text-violet-900">
                {demoNotice}
              </div>
            )}

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <div>
                <label htmlFor="demo-seed" className="block text-[11px] font-medium text-slate-700">Random Seed</label>
                <input
                  id="demo-seed"
                  type="number"
                  min={1}
                  max={9999999}
                  value={demoSeed}
                  onChange={(e) => setDemoSeed(Number(e.target.value) || 42)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                />
              </div>
              <div>
                <label htmlFor="demo-custs" className="block text-[11px] font-medium text-slate-700">
                  Customers (500–1,000)
                </label>
                <input
                  id="demo-custs"
                  type="number"
                  min={500}
                  max={1000}
                  value={demoCount}
                  onChange={(e) => setDemoCount(Math.min(1000, Math.max(500, Number(e.target.value) || 650)))}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                />
              </div>
              <div>
                <label htmlFor="demo-months" className="block text-[11px] font-medium text-slate-700">
                  History Window (3–6 Months)
                </label>
                <input
                  id="demo-months"
                  type="number"
                  min={3}
                  max={6}
                  value={demoMonths}
                  onChange={(e) => setDemoMonths(Math.min(6, Math.max(3, Number(e.target.value) || 4)))}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={demoBusy}
                  onClick={() => handleGenerateDemo(false)}
                  className="rounded-lg bg-violet-700 px-3 py-1.5 font-semibold text-white hover:bg-violet-800 disabled:opacity-50"
                >
                  {demoStatus?.demo_dataset_present ? 'Dataset Ready' : 'Generate Demo Dataset'}
                </button>
                <button
                  type="button"
                  disabled={demoBusy}
                  onClick={() => handleGenerateDemo(true)}
                  className="rounded-lg border border-violet-300 bg-white px-3 py-1.5 font-semibold text-violet-900 hover:bg-violet-100 disabled:opacity-50"
                >
                  Regenerate (With Seed)
                </button>
              </div>

              {demoStatus?.demo_dataset_present && (
                <div className="flex flex-wrap items-center gap-2">
                  <label className="inline-flex items-center gap-1.5 text-[11px] text-rose-800">
                    <input
                      type="checkbox"
                      checked={demoConfirmReset}
                      onChange={(e) => setDemoConfirmReset(e.target.checked)}
                      className="h-3.5 w-3.5 accent-rose-700"
                    />
                    Confirm reset simulated data only
                  </label>
                  <button
                    type="button"
                    disabled={demoBusy || !demoConfirmReset}
                    onClick={handleResetDemo}
                    className="inline-flex items-center gap-1 rounded-lg bg-rose-700 px-3 py-1.5 font-semibold text-white hover:bg-rose-800 disabled:opacity-40"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Reset Demo Data
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Horizontally Scrollable Accessible 4-Section Tablist */}
        <div
          role="tablist"
          aria-label="Intelligence Sections"
          className="flex gap-1.5 overflow-x-auto border-t border-slate-100 pt-3"
        >
          {tabs.map((t) => {
            const Icon = t.icon;
            const selected = subTab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => setSubTab(t.id)}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition ${
                  selected
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200 hover:text-slate-900'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {t.label}
              </button>
            );
          })}
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          {error}
        </div>
      )}

      {loading && !overview ? (
        <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-500">
          Calculating Customer & Business Intelligence metrics...
        </div>
      ) : (
        <>
          {subTab === 'overview' && overview && <BusinessOverviewTab data={overview} />}
          {subTab === 'customers' && <CustomerDatabaseTab dataScope={dataScope} />}
          {subTab === 'loyalty' && loyalty && (
            <CustomerLoyaltyTab data={loyalty} onConfigUpdated={loadAll} />
          )}
          {subTab === 'bills' && purchase && (
            <BillsAnalyticsTab
              data={purchase}
              period={period}
              startDate={startDate}
              endDate={endDate}
              dataScope={dataScope}
              selectedCategory={categoryFilter}
              onCategoryChange={setCategoryFilter}
              onDataUpdated={loadAll}
            />
          )}
        </>
      )}
    </div>
  );
}
