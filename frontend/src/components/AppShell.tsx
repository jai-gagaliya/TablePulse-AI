import React, { useEffect, useState } from 'react';
import {
  BarChart3,
  Bell,
  BriefcaseBusiness,
  CalendarClock,
  Camera,
  Film,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Map,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  ShieldCheck,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { useApp } from '../context/AppContext';
import { SystemModeBadge } from './StatusBadges';

export type NavTab =
  | 'overview'
  | 'floorplan'
  | 'intelligence'
  | 'cameras'
  | 'video-testing'
  | 'waitlist'
  | 'reservations'
  | 'analytics'
  | 'settings';

interface AppShellProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  children: React.ReactNode;
}

export function AppShell({ activeTab, onSelectTab, children }: AppShellProps) {
  const { user, settings, overview, notifications, wsConnected, toast, dismissToast, logout, refreshAll } = useApp();
  const [clock, setClock] = useState(() => new Date());
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [sidebarCompact, setSidebarCompact] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 1024 && window.innerWidth < 1280 : false
  );

  useEffect(() => {
    const id = window.setInterval(() => setClock(new Date()), 1000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    if (!mobileMenuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMobileMenuOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [mobileMenuOpen]);

  const unreadCount = notifications.filter((n) => !n.is_read).length;
  const isAdmin = user?.role === 'admin';

  const navItems: Array<{ id: NavTab; label: string; icon: React.ComponentType<{ className?: string }>; adminOnly?: boolean }> = [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'floorplan', label: 'Live Floor Plan', icon: Map },
    { id: 'intelligence', label: 'Intelligence', icon: BriefcaseBusiness, adminOnly: true },
    { id: 'cameras', label: 'Camera Management', icon: Camera, adminOnly: true },
    { id: 'video-testing', label: 'Video Testing', icon: Film, adminOnly: true },
    { id: 'waitlist', label: 'Waiting List', icon: ListChecks },
    { id: 'reservations', label: 'Reservations', icon: CalendarClock },
    { id: 'analytics', label: 'Analytics', icon: BarChart3, adminOnly: true },
    { id: 'settings', label: 'Settings', icon: Settings, adminOnly: true },
  ];

  const visibleNav = navItems.filter((item) => !item.adminOnly || isAdmin);

  const handleMarkAllRead = async () => {
    await api.markAllNotificationsRead();
    await refreshAll();
  };

  return (
    <div className="flex min-h-dvh bg-slate-50 text-slate-900">
      {/* Desktop / Tablet Collapsible Sidebar */}
      <aside
        className={`hidden shrink-0 flex-col border-r border-slate-200 bg-white transition-[width] duration-200 lg:flex ${
          sidebarCompact ? 'w-[72px]' : 'w-60'
        }`}
      >
        <div className={`flex h-16 items-center border-b border-slate-200 ${sidebarCompact ? 'justify-center px-2' : 'justify-between px-4'}`}>
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-white font-bold text-sm">
              TP
            </div>
            {!sidebarCompact && (
              <div className="min-w-0">
                <div className="truncate text-sm font-semibold tracking-tight text-slate-900">TablePulse AI</div>
                <div className="truncate text-[11px] text-slate-500">Vision Operations</div>
              </div>
            )}
          </div>
          {!sidebarCompact && (
            <button
              type="button"
              onClick={() => setSidebarCompact(true)}
              aria-label="Collapse sidebar"
              title="Collapse sidebar"
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            >
              <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
        </div>

        <nav className="flex-1 space-y-1 p-2.5" aria-label="Primary">
          {sidebarCompact && (
            <button
              type="button"
              onClick={() => setSidebarCompact(false)}
              aria-label="Expand sidebar"
              title="Expand sidebar"
              className="mb-2 flex w-full items-center justify-center rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
            >
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
          {visibleNav.map((item) => {
            const Icon = item.icon;
            const current = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                aria-current={current ? 'page' : undefined}
                aria-label={item.label}
                title={item.label}
                onClick={() => onSelectTab(item.id)}
                className={`flex w-full items-center rounded-lg py-2.5 text-sm font-medium transition ${
                  sidebarCompact ? 'justify-center px-2' : 'gap-3 px-3'
                } ${
                  current
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                {!sidebarCompact && <span className="truncate">{item.label}</span>}
              </button>
            );
          })}
        </nav>

        <div className={`border-t border-slate-200 text-xs text-slate-500 ${sidebarCompact ? 'flex justify-center p-3' : 'p-4'}`}>
          <div className="flex items-center gap-1.5 font-medium text-slate-700" title="Zero facial recognition. No raw CCTV video saved to disk.">
            <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            {!sidebarCompact && <span>Privacy-First Vision</span>}
          </div>
          {!sidebarCompact && (
            <p className="mt-1 leading-relaxed">
              Zero facial recognition. No raw CCTV video saved to disk.
            </p>
          )}
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Navigation */}
        <header className="sticky top-0 z-20 flex min-h-16 items-center justify-between gap-2 border-b border-slate-200 bg-white/95 px-3 py-2 backdrop-blur sm:px-6">
          <div className="flex min-w-0 items-center gap-2 sm:gap-3">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open navigation menu"
              aria-expanded={mobileMenuOpen}
              className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden shrink-0"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-slate-900">
                {settings?.name || 'Restaurant Dashboard'}
              </div>
              <div className="truncate text-[11px] text-slate-500">
                {clock.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })} •{' '}
                {clock.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
              </div>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-3">
            <div>
              {overview && <SystemModeBadge mode={overview.system_mode} />}
            </div>

            <span
              title={wsConnected ? 'Real-time WebSocket connected' : 'Reconnecting WebSocket...'}
              className={`hidden md:inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium ${
                wsConnected ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'
              }`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${wsConnected ? 'bg-emerald-500' : 'bg-amber-500'}`} />
              {wsConnected ? 'Live Sync' : 'Syncing'}
            </span>

            <div className="relative">
              <button
                type="button"
                onClick={() => setNotifOpen((v) => !v)}
                aria-label="Toggle notifications"
                className="relative rounded-lg border border-slate-200 bg-white p-2 text-slate-600 hover:bg-slate-50 hover:text-slate-900"
              >
                <Bell className="h-4 w-4" />
                {unreadCount > 0 && (
                  <span className="absolute -right-1 -top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white">
                    {unreadCount > 9 ? '9+' : unreadCount}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div className="fixed right-3 top-16 sm:absolute sm:right-0 sm:top-auto sm:mt-2 w-[min(24rem,calc(100vw-1.5rem))] rounded-xl border border-slate-200 bg-white shadow-xl z-40">
                  <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
                    <span className="text-xs font-semibold text-slate-900">Live Alerts ({unreadCount} unread)</span>
                    <button
                      type="button"
                      onClick={handleMarkAllRead}
                      className="text-xs font-medium text-blue-600 hover:text-blue-700"
                    >
                      Mark all read
                    </button>
                  </div>
                  <div className="max-h-80 overflow-y-auto overscroll-contain divide-y divide-slate-100">
                    {notifications.length === 0 ? (
                      <div className="p-6 text-center text-xs text-slate-500">No notifications yet.</div>
                    ) : (
                      notifications.slice(0, 20).map((n) => (
                        <div key={n.id} className={`px-4 py-3 text-xs ${n.is_read ? 'bg-white' : 'bg-blue-50/40'}`}>
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-slate-900">{n.title}</span>
                            <span className="shrink-0 text-[10px] text-slate-400">
                              {new Date(n.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                            </span>
                          </div>
                          <p className="mt-0.5 text-slate-600">{n.message}</p>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="flex items-center gap-2 border-l border-slate-200 pl-2 sm:pl-3">
              <div className="hidden sm:block text-right">
                <div className="text-xs font-semibold text-slate-900">{user?.name}</div>
                <div className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                  {user?.role === 'admin' ? 'Administrator' : 'Receptionist'}
                </div>
              </div>
              <button
                type="button"
                onClick={logout}
                title="Sign out"
                aria-label="Sign out"
                className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          </div>
        </header>

        {/* Mobile/Tablet Navigation Drawer */}
        {mobileMenuOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
            <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-[1px]" onClick={() => setMobileMenuOpen(false)} />
            <div className="relative flex w-[min(18rem,82vw)] flex-col bg-white p-4 shadow-xl overflow-y-auto overscroll-contain">
              <div className="flex items-center justify-between border-b border-slate-200 pb-3">
                <div className="flex items-center gap-2">
                  <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-900 text-xs font-bold text-white">
                    TP
                  </div>
                  <span className="text-sm font-semibold">TablePulse AI</span>
                </div>
                <button
                  type="button"
                  onClick={() => setMobileMenuOpen(false)}
                  aria-label="Close navigation menu"
                  className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
              <nav className="mt-4 flex-1 space-y-1">
                {visibleNav.map((item) => {
                  const Icon = item.icon;
                  const current = activeTab === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      aria-current={current ? 'page' : undefined}
                      onClick={() => {
                        onSelectTab(item.id);
                        setMobileMenuOpen(false);
                      }}
                      className={`flex w-full items-center gap-3 rounded-lg px-3 py-3 text-sm font-medium ${
                        current ? 'bg-slate-900 text-white' : 'text-slate-700 hover:bg-slate-100'
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      {item.label}
                    </button>
                  );
                })}
              </nav>
              <div className="mt-4 border-t border-slate-200 pt-3 text-xs text-slate-500">
                <div className="flex items-center gap-1.5 font-medium text-slate-700">
                  <ShieldCheck className="h-4 w-4 text-emerald-600" />
                  Privacy-First Vision
                </div>
              </div>
            </div>
          </div>
        )}

        <main className="flex-1 p-3 sm:p-5 lg:p-6">
          <div className="mx-auto w-full max-w-[1680px] space-y-5 sm:space-y-6">{children}</div>
        </main>
      </div>

      {/* Live Toast Notification */}
      {toast && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-4 inset-x-3 sm:inset-x-auto sm:right-4 z-50 sm:w-80 rounded-xl border border-slate-200 bg-white p-4 shadow-lg"
        >
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="text-xs font-semibold text-slate-900">{toast.title}</div>
              <p className="mt-1 text-xs text-slate-600">{toast.message}</p>
            </div>
            <button type="button" onClick={dismissToast} aria-label="Dismiss alert" className="shrink-0 text-slate-400 hover:text-slate-700">
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
