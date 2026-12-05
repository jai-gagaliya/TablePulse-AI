import { useEffect, useState } from 'react';
import { AppShell, type NavTab } from './components/AppShell';
import { AppProvider, useApp } from './context/AppContext';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { CameraManagementPage } from './pages/CameraManagementPage';
import { IntelligencePage } from './pages/IntelligencePage';
import { LiveFloorPlanPage } from './pages/LiveFloorPlanPage';
import { LoginPage } from './pages/LoginPage';
import { OverviewPage } from './pages/OverviewPage';
import { ReservationsPage } from './pages/ReservationsPage';
import { SettingsPage } from './pages/SettingsPage';
import { VideoTestingPage } from './pages/VideoTestingPage';
import { WaitlistPage } from './pages/WaitlistPage';

function DashboardRouter() {
  const { user, loadingAuth } = useApp();
  const [activeTab, setActiveTab] = useState<NavTab>('overview');

  useEffect(() => {
    if (!user) setActiveTab('overview');
  }, [user]);

  if (loadingAuth) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">
        Connecting to TablePulse AI...
      </div>
    );
  }

  if (!user) {
    return <LoginPage />;
  }

  const isAdmin = user.role === 'admin';
  const safeTab: NavTab =
    !isAdmin &&
    (activeTab === 'intelligence' ||
      activeTab === 'cameras' ||
      activeTab === 'video-testing' ||
      activeTab === 'analytics' ||
      activeTab === 'settings')
      ? 'overview'
      : activeTab;

  return (
    <AppShell activeTab={safeTab} onSelectTab={setActiveTab}>
      {safeTab === 'overview' && <OverviewPage onGoToFloorPlan={() => setActiveTab('floorplan')} />}
      {safeTab === 'floorplan' && <LiveFloorPlanPage />}
      {safeTab === 'intelligence' && isAdmin && <IntelligencePage />}
      {safeTab === 'cameras' && isAdmin && <CameraManagementPage />}
      {safeTab === 'video-testing' && isAdmin && <VideoTestingPage />}
      {safeTab === 'waitlist' && <WaitlistPage />}
      {safeTab === 'reservations' && <ReservationsPage />}
      {safeTab === 'analytics' && isAdmin && <AnalyticsPage />}
      {safeTab === 'settings' && isAdmin && <SettingsPage />}
    </AppShell>
  );
}

export default function App() {
  return (
    <AppProvider>
      <DashboardRouter />
    </AppProvider>
  );
}
