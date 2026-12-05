import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { api, getStoredToken, setStoredToken } from '../api/client';
import type {
  AppNotification,
  CameraInfo,
  OverviewMetrics,
  ReservationItem,
  RestaurantSettings,
  RestaurantTable,
  User,
  VideoTestSessionSnapshot,
  WaitlistEntry,
} from '../types';

interface AppContextValue {
  user: User | null;
  loadingAuth: boolean;
  settings: RestaurantSettings | null;
  overview: OverviewMetrics | null;
  tables: RestaurantTable[];
  cameras: CameraInfo[];
  waitlist: WaitlistEntry[];
  reservations: ReservationItem[];
  notifications: AppNotification[];
  wsConnected: boolean;
  autoCycleRunning: boolean;
  cvOverlayBoxes: Record<string, number[][]>;
  videoTestSession: VideoTestSessionSnapshot | null;
  setVideoTestSession: React.Dispatch<React.SetStateAction<VideoTestSessionSnapshot | null>>;
  toast: { id: string; title: string; message: string; severity: string } | null;
  dismissToast: () => void;
  setSession: (token: string, user: User) => void;
  logout: () => void;
  refreshAll: () => Promise<void>;
  refreshWaitlist: () => Promise<void>;
  refreshReservations: () => Promise<void>;
  refreshCameras: () => Promise<void>;
  refreshSettings: () => Promise<void>;
  refreshDemoStatus: () => Promise<void>;
}

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loadingAuth, setLoadingAuth] = useState(true);
  const [settings, setSettings] = useState<RestaurantSettings | null>(null);
  const [overview, setOverview] = useState<OverviewMetrics | null>(null);
  const [tables, setTables] = useState<RestaurantTable[]>([]);
  const [cameras, setCameras] = useState<CameraInfo[]>([]);
  const [waitlist, setWaitlist] = useState<WaitlistEntry[]>([]);
  const [reservations, setReservations] = useState<ReservationItem[]>([]);
  const [notifications, setNotifications] = useState<AppNotification[]>([]);
  const [wsConnected, setWsConnected] = useState(false);
  const [autoCycleRunning, setAutoCycleRunning] = useState(false);
  const [cvOverlayBoxes, setCvOverlayBoxes] = useState<Record<string, number[][]>>({});
  const [videoTestSession, setVideoTestSession] = useState<VideoTestSessionSnapshot | null>(null);
  const [toast, setToast] = useState<{ id: string; title: string; message: string; severity: string } | null>(null);

  const wsRef = useRef<WebSocket | null>(null);

  const refreshSettings = useCallback(async () => {
    const s = await api.getSettings();
    setSettings(s);
  }, []);

  const refreshCameras = useCallback(async () => {
    const c = await api.listCameras();
    setCameras(c);
  }, []);

  const refreshWaitlist = useCallback(async () => {
    const w = await api.listWaitlist();
    setWaitlist(w);
  }, []);

  const refreshReservations = useCallback(async () => {
    const r = await api.listReservations();
    setReservations(r);
  }, []);

  const refreshDemoStatus = useCallback(async () => {
    const d = await api.demoStatus();
    setAutoCycleRunning(d.auto_cycle_running);
  }, []);

  const refreshAll = useCallback(async () => {
    const [s, ov, tbls, cams, wl, res, ntfs, demoSt] = await Promise.all([
      api.getSettings(),
      api.getOverview(),
      api.listTables(),
      api.listCameras(),
      api.listWaitlist(),
      api.listReservations(),
      api.listNotifications(),
      api.demoStatus(),
    ]);
    setSettings(s);
    setOverview(ov);
    setTables(tbls);
    setCameras(cams);
    setWaitlist(wl);
    setReservations(res);
    setNotifications(ntfs);
    setAutoCycleRunning(demoSt.auto_cycle_running);
  }, []);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setLoadingAuth(false);
      return;
    }
    api
      .me()
      .then((u) => {
        setUser(u);
        refreshAll().catch(() => {});
      })
      .catch(() => {
        setStoredToken(null);
        setUser(null);
      })
      .finally(() => setLoadingAuth(false));
  }, [refreshAll]);

  // Live WebSocket subscription when authenticated
  useEffect(() => {
    if (!user) {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      setWsConnected(false);
      return;
    }

    let cancelled = false;
    let retryTimer: number | undefined;
    let pingTimer: number | undefined;

    const connect = () => {
      const token = getStoredToken();
      if (!token || cancelled) return;
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const ws = new WebSocket(`${proto}//${window.location.host}/ws/live?token=${encodeURIComponent(token)}`);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!cancelled) setWsConnected(true);
        pingTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send('ping');
        }, 25000);
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'snapshot') {
            if (msg.data?.overview) setOverview(msg.data.overview);
            if (msg.data?.tables) setTables(msg.data.tables);
            if (msg.data?.notifications) setNotifications(msg.data.notifications);
          } else if (msg.type === 'table_updated') {
            const updated: RestaurantTable = msg.data;
            setTables((prev) => {
              const exists = prev.some((t) => t.id === updated.id);
              return exists ? prev.map((t) => (t.id === updated.id ? updated : t)) : [...prev, updated];
            });
          } else if (msg.type === 'table_created') {
            const created: RestaurantTable = msg.data;
            setTables((prev) => (prev.some((t) => t.id === created.id) ? prev : [...prev, created]));
            api.getOverview().then(setOverview).catch(() => {});
          } else if (msg.type === 'table_deleted') {
            setTables((prev) => prev.filter((t) => t.id !== msg.data.id));
            api.getOverview().then(setOverview).catch(() => {});
          } else if (msg.type === 'overview_updated') {
            setOverview(msg.data);
          } else if (msg.type === 'tables_snapshot') {
            if (Array.isArray(msg.data)) {
              setTables(msg.data);
            }
          } else if (msg.type === 'layout_updated') {
            if (Array.isArray(msg.data?.tables)) {
              const cid = msg.data.camera_id;
              const incoming: RestaurantTable[] = msg.data.tables;
              setTables((prev) => {
                const keptOther = cid ? prev.filter((t) => t.camera_id !== cid) : [];
                return [...keptOther, ...incoming];
              });
            }
            api.getOverview().then(setOverview).catch(() => {});
          } else if (msg.type === 'notification_created') {
            const ntf: AppNotification = msg.data;
            setNotifications((prev) => [ntf, ...prev.slice(0, 49)]);
            setToast({
              id: ntf.id,
              title: ntf.title,
              message: ntf.message,
              severity: ntf.severity,
            });
          } else if (msg.type === 'waitlist_updated') {
            api.listWaitlist().then(setWaitlist).catch(() => {});
            api.getOverview().then(setOverview).catch(() => {});
          } else if (msg.type === 'camera_health') {
            api.listCameras().then(setCameras).catch(() => {});
          } else if (msg.type === 'cv_overlay') {
            const cid = msg.data?.camera_id;
            if (cid) {
              setCvOverlayBoxes((prev) => ({ ...prev, [cid]: msg.data.person_boxes || [] }));
            }
          } else if (msg.type === 'video_test_update') {
            setVideoTestSession(msg.data as VideoTestSessionSnapshot);
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onclose = () => {
        if (pingTimer) window.clearInterval(pingTimer);
        if (!cancelled) {
          setWsConnected(false);
          retryTimer = window.setTimeout(connect, 3000);
        }
      };
    };

    connect();

    return () => {
      cancelled = true;
      if (pingTimer) window.clearInterval(pingTimer);
      if (retryTimer) window.clearTimeout(retryTimer);
      if (wsRef.current) wsRef.current.close();
    };
  }, [user]);

  // Auto-dismiss toast after 5s
  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 5000);
    return () => window.clearTimeout(t);
  }, [toast]);

  const setSession = (token: string, u: User) => {
    setStoredToken(token);
    setUser(u);
    refreshAll().catch(() => {});
  };

  const logout = () => {
    api.logout().catch(() => {});
    setStoredToken(null);
    setUser(null);
    setSettings(null);
    setOverview(null);
    setTables([]);
    setCameras([]);
    setWaitlist([]);
    setReservations([]);
    setNotifications([]);
    setAutoCycleRunning(false);
    setCvOverlayBoxes({});
    setVideoTestSession(null);
    setToast(null);
  };

  return (
    <AppContext.Provider
      value={{
        user,
        loadingAuth,
        settings,
        overview,
        tables,
        cameras,
        waitlist,
        reservations,
        notifications,
        wsConnected,
        autoCycleRunning,
        cvOverlayBoxes,
        videoTestSession,
        setVideoTestSession,
        toast,
        dismissToast: () => setToast(null),
        setSession,
        logout,
        refreshAll,
        refreshWaitlist,
        refreshReservations,
        refreshCameras,
        refreshSettings,
        refreshDemoStatus,
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used inside AppProvider');
  return ctx;
}
