import type {
  AnalyticsData,
  AppNotification,
  BootstrapStatus,
  CameraConnectivityResult,
  CameraInfo,
  CameraSourceType,
  OverviewMetrics,
  ReservationItem,
  ReservationStatus,
  RestaurantSettings,
  RestaurantTable,
  TableRegionPoint,
  TableStatus,
  TestVideoItem,
  User,
  UserRole,
  VideoTestRegion,
  VideoTestSessionSnapshot,
  WaitlistEntry,
  AgeGroup,
  BusinessOverviewData,
  DemoDatasetStatus,
  IntelBill,
  IntelCustomer,
  IntelDataScope,
  IntelPeriod,
  LoyaltyAnalyticsData,
  LoyaltyConfig,
  PaymentMethod,
  PurchaseAnalyticsData,
} from '../types';

const TOKEN_KEY = 'tablepulse_jwt';

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});
  if (!(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(path, { ...options, headers });
  if (!resp.ok) {
    if (
      resp.status === 401 &&
      path !== '/api/auth/login' &&
      path !== '/api/auth/setup' &&
      path !== '/api/auth/bootstrap-status'
    ) {
      setStoredToken(null);
    }
    let msg = `Request failed (${resp.status})`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) {
        msg = typeof errBody.detail === 'string' ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // keep status text
    }
    throw new Error(msg);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return resp.json() as Promise<T>;
}

export const api = {
  // Auth
  bootstrapStatus: () => request<BootstrapStatus>('/api/auth/bootstrap-status'),
  setup: (body: {
    restaurant_name: string;
    admin_name: string;
    admin_email: string;
    admin_password: string;
    receptionist_name?: string;
    receptionist_email?: string;
    receptionist_password?: string;
  }) => request<{ access_token: string; user: User }>('/api/auth/setup', { method: 'POST', body: JSON.stringify(body) }),
  login: (email: string, password: string) =>
    request<{ access_token: string; user: User }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  me: () => request<User>('/api/auth/me'),
  logout: () => request<{ status: string }>('/api/auth/logout', { method: 'POST' }),
  listUsers: () => request<User[]>('/api/auth/users'),
  createUser: (body: { name: string; email: string; password: string; role: UserRole }) =>
    request<User>('/api/auth/users', { method: 'POST', body: JSON.stringify(body) }),

  // Settings
  getSettings: () => request<RestaurantSettings>('/api/settings/restaurant'),
  updateSettings: (body: Partial<RestaurantSettings>) =>
    request<RestaurantSettings>('/api/settings/restaurant', { method: 'PATCH', body: JSON.stringify(body) }),

  // Overview & Tables
  getOverview: () => request<OverviewMetrics>('/api/dashboard/overview'),
  listTables: () => request<RestaurantTable[]>('/api/tables'),
  createTable: (body: {
    table_number: string;
    capacity: number;
    zone: string;
    floor_x?: number;
    floor_y?: number;
    camera_id?: string | null;
    occupancy_region?: TableRegionPoint[] | null;
  }) => request<RestaurantTable>('/api/tables', { method: 'POST', body: JSON.stringify(body) }),
  updateTable: (
    tableId: string,
    body: Partial<{
      table_number: string;
      capacity: number;
      zone: string;
      floor_x: number;
      floor_y: number;
      camera_id: string | null;
      occupancy_region: TableRegionPoint[] | null;
      notes: string;
    }>
  ) => request<RestaurantTable>(`/api/tables/${tableId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteTable: (tableId: string) => request<void>(`/api/tables/${tableId}`, { method: 'DELETE' }),
  overrideTableStatus: (tableId: string, body: { status: TableStatus; notes?: string; detected_people_count?: number }) =>
    request<RestaurantTable>(`/api/tables/${tableId}/status`, { method: 'POST', body: JSON.stringify(body) }),

  // Cameras
  listCameras: () => request<CameraInfo[]>('/api/cameras'),
  createCamera: (body: {
    name: string;
    zone: string;
    source_type: CameraSourceType;
    stream_url: string;
    fps_target?: number;
  }) => request<CameraInfo>('/api/cameras', { method: 'POST', body: JSON.stringify(body) }),
  deleteCamera: (cameraId: string) => request<void>(`/api/cameras/${cameraId}`, { method: 'DELETE' }),
  testCamera: (cameraId: string) => request<CameraConnectivityResult>(`/api/cameras/${cameraId}/test`, { method: 'POST' }),
  startCameraCV: (cameraId: string) => request<CameraInfo>(`/api/cameras/${cameraId}/start-cv`, { method: 'POST' }),
  stopCameraCV: (cameraId: string) => request<CameraInfo>(`/api/cameras/${cameraId}/stop-cv`, { method: 'POST' }),
  fetchCameraSnapshotBlobUrl: async (cameraId: string): Promise<string> => {
    const token = getStoredToken();
    const resp = await fetch(`/api/cameras/${cameraId}/snapshot?t=${Date.now()}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err?.detail || 'Failed to capture camera frame');
    }
    const blob = await resp.blob();
    return URL.createObjectURL(blob);
  },

  // Waitlist
  listWaitlist: () => request<WaitlistEntry[]>('/api/waitlist'),
  addWaitlist: (body: { guest_name: string; party_size: number; preferred_zone: string; phone?: string; notes?: string }) =>
    request<WaitlistEntry>('/api/waitlist', { method: 'POST', body: JSON.stringify(body) }),
  seatWaitlist: (entryId: string, tableId: string) =>
    request<WaitlistEntry>(`/api/waitlist/${entryId}/seat`, { method: 'POST', body: JSON.stringify({ table_id: tableId }) }),
  cancelWaitlist: (entryId: string) =>
    request<WaitlistEntry>(`/api/waitlist/${entryId}/cancel`, { method: 'POST' }),

  // Reservations
  listReservations: () => request<ReservationItem[]>('/api/reservations'),
  createReservation: (body: {
    guest_name: string;
    party_size: number;
    reserved_for: string;
    table_id?: string | null;
    preferred_zone: string;
    phone?: string;
    notes?: string;
  }) => request<ReservationItem>('/api/reservations', { method: 'POST', body: JSON.stringify(body) }),
  updateReservation: (resId: string, status: ReservationStatus) =>
    request<ReservationItem>(`/api/reservations/${resId}`, { method: 'PATCH', body: JSON.stringify({ status }) }),

  // Notifications
  listNotifications: () => request<AppNotification[]>('/api/notifications'),
  markAllNotificationsRead: () => request<{ status: string }>('/api/notifications/mark-read', { method: 'POST' }),
  markNotificationRead: (id: string) => request<{ status: string }>(`/api/notifications/${id}/read`, { method: 'POST' }),

  // Analytics
  getAnalytics: (period: 'daily' | 'weekly' | 'monthly') =>
    request<AnalyticsData>(`/api/analytics?period=${period}`),

  // Demo Mode
  demoStatus: () => request<{ demo_mode_active: boolean; auto_cycle_running: boolean }>('/api/demo/status'),
  demoActivate: () => request<{ demo_mode_active: boolean; auto_cycle_running: boolean }>('/api/demo/activate', { method: 'POST' }),
  demoDeactivate: () => request<{ demo_mode_active: boolean; auto_cycle_running: boolean }>('/api/demo/deactivate', { method: 'POST' }),
  demoStartAuto: () => request<{ auto_cycle_running: boolean }>('/api/demo/auto-cycle/start', { method: 'POST' }),
  demoStopAuto: () => request<{ auto_cycle_running: boolean }>('/api/demo/auto-cycle/stop', { method: 'POST' }),
  demoOccupy: (tableId?: string) =>
    request('/api/demo/simulate/occupy', { method: 'POST', body: JSON.stringify({ table_id: tableId ?? null }) }),
  demoVacate: (tableId?: string) =>
    request('/api/demo/simulate/vacate', { method: 'POST', body: JSON.stringify({ table_id: tableId ?? null, needs_cleaning: true }) }),
  demoNeedsCleaning: (tableId?: string) =>
    request('/api/demo/simulate/needs-cleaning', { method: 'POST', body: JSON.stringify({ table_id: tableId ?? null }) }),
  demoCameraDisconnect: (cameraId?: string) =>
    request('/api/demo/simulate/camera-disconnect', { method: 'POST', body: JSON.stringify({ camera_id: cameraId ?? null }) }),
  demoCameraReconnect: (cameraId?: string) =>
    request('/api/demo/simulate/camera-reconnect', { method: 'POST', body: JSON.stringify({ camera_id: cameraId ?? null }) }),

  // Isolated Video Testing
  listTestVideos: () => request<TestVideoItem[]>('/api/video-test/videos'),
  uploadTestVideo: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<TestVideoItem>('/api/video-test/videos', { method: 'POST', body: form });
  },
  deleteTestVideo: (videoId: string) => request<void>(`/api/video-test/videos/${videoId}`, { method: 'DELETE' }),
  fetchTestVideoFrameBlobUrl: async (videoId: string, frameIndex: number): Promise<string> => {
    const token = getStoredToken();
    const resp = await fetch(`/api/video-test/videos/${videoId}/frame?frame_index=${frameIndex}&t=${Date.now()}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) throw new Error('Unable to load video frame');
    return URL.createObjectURL(await resp.blob());
  },
  saveTestVideoRegions: (videoId: string, regions: VideoTestRegion[]) =>
    request<{ video_id: string; regions: VideoTestRegion[] }>(`/api/video-test/videos/${videoId}/regions`, {
      method: 'PUT',
      body: JSON.stringify({ regions }),
    }),
  startVideoTestSession: (body: {
    video_id: string;
    regions: VideoTestRegion[];
    model_name: string;
    confidence_threshold: number;
    occupy_confirm_seconds: number;
    vacate_confirm_seconds: number;
    grace_period_seconds: number;
    sensitivity: string;
    playback_speed: number;
    autonomous_layout?: boolean;
    enable_contour_supplement?: boolean;
  }) =>
    request<VideoTestSessionSnapshot>('/api/video-test/sessions/start', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  stopVideoTestSession: (sessionId: string) =>
    request<VideoTestSessionSnapshot>(`/api/video-test/sessions/${sessionId}/stop`, { method: 'POST' }),
  getVideoTestSession: (sessionId: string) =>
    request<VideoTestSessionSnapshot>(`/api/video-test/sessions/${sessionId}`),
  fetchAnnotatedFrameBlobUrl: async (sessionId: string): Promise<string> => {
    const token = getStoredToken();
    const resp = await fetch(`/api/video-test/sessions/${sessionId}/annotated?t=${Date.now()}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) throw new Error('No annotated frame yet');
    return URL.createObjectURL(await resp.blob());
  },
  fetchOriginalSessionFrameBlobUrl: async (sessionId: string): Promise<string> => {
    const token = getStoredToken();
    const resp = await fetch(`/api/video-test/sessions/${sessionId}/original?t=${Date.now()}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) throw new Error('No original frame yet');
    return URL.createObjectURL(await resp.blob());
  },

  // Customer & Business Intelligence
  getMenuCatalog: () =>
    request<Array<{ item_name: string; category: string; unit_price_inr: number }>>('/api/intelligence/menu'),

  lookupCustomerByPhone: (phone: string, dataScope: IntelDataScope = 'genuine') =>
    request<{ found: boolean; customer: IntelCustomer | null }>(
      `/api/intelligence/customers/lookup?phone=${encodeURIComponent(phone)}&data_scope=${dataScope}`
    ),

  createCustomerWithConsent: (body: {
    full_name: string;
    phone: string;
    age_group?: AgeGroup | null;
    consent_granted: boolean;
    consent_notes?: string;
  }) => request<IntelCustomer>('/api/intelligence/customers', { method: 'POST', body: JSON.stringify(body) }),

  closeTableBill: (body: {
    table_id?: string | null;
    table_number?: string | null;
    party_size?: number | null;
    items: Array<{ item_name: string; category: string; quantity: number; unit_price_inr: number }>;
    discount_inr?: number;
    tax_rate_pct?: number;
    payment_method?: PaymentMethod;
    customer?: {
      customer_name?: string | null;
      phone?: string | null;
      age_group?: AgeGroup | null;
      consent_granted: boolean;
    } | null;
    mark_table_needs_cleaning?: boolean;
    mark_table_available?: boolean;
  }) => request<IntelBill>('/api/intelligence/bills', { method: 'POST', body: JSON.stringify(body) }),

  listCustomers: (params: {
    search?: string;
    age_group?: string;
    sort_by?: 'last_visit' | 'total_visits' | 'total_spent';
    data_scope?: IntelDataScope;
    limit?: number;
    offset?: number;
  }) => {
    const q = new URLSearchParams();
    if (params.search) q.set('search', params.search);
    if (params.age_group) q.set('age_group', params.age_group);
    if (params.sort_by) q.set('sort_by', params.sort_by);
    if (params.data_scope) q.set('data_scope', params.data_scope);
    if (params.limit) q.set('limit', String(params.limit));
    if (params.offset) q.set('offset', String(params.offset));
    return request<{ total: number; is_simulated: boolean; data_label: string; items: IntelCustomer[] }>(
      `/api/intelligence/customers?${q.toString()}`
    );
  },

  getCustomerProfile: (customerId: string) =>
    request<{
      customer: IntelCustomer;
      bills: IntelBill[];
      frequent_items: Array<{ item_name: string; category: string; quantity: number; total_spent_inr: number }>;
      consent_history: Array<{ id: string; action: string; recorded_by: string; notes: string; created_at: string }>;
    }>(`/api/intelligence/customers/${customerId}`),

  updateCustomerProfile: (
    customerId: string,
    body: { full_name?: string; age_group?: AgeGroup | null; clear_age_group?: boolean }
  ) => request<IntelCustomer>(`/api/intelligence/customers/${customerId}`, { method: 'PATCH', body: JSON.stringify(body) }),

  withdrawCustomerConsent: (customerId: string, reason: string) =>
    request<{ customer_id: string; consent_status: string; anonymized: boolean }>(
      `/api/intelligence/customers/${customerId}/withdraw-consent`,
      { method: 'POST', body: JSON.stringify({ reason }) }
    ),

  getIntelligenceOverview: (params: {
    period: IntelPeriod;
    start_date?: string;
    end_date?: string;
    data_scope?: IntelDataScope;
  }) => {
    const q = new URLSearchParams({ period: params.period, data_scope: params.data_scope || 'auto' });
    if (params.start_date) q.set('start_date', params.start_date);
    if (params.end_date) q.set('end_date', params.end_date);
    return request<BusinessOverviewData>(`/api/intelligence/overview?${q.toString()}`);
  },

  getLoyaltyAnalytics: (params: {
    period: IntelPeriod;
    start_date?: string;
    end_date?: string;
    data_scope?: IntelDataScope;
  }) => {
    const q = new URLSearchParams({ period: params.period, data_scope: params.data_scope || 'auto' });
    if (params.start_date) q.set('start_date', params.start_date);
    if (params.end_date) q.set('end_date', params.end_date);
    return request<LoyaltyAnalyticsData>(`/api/intelligence/loyalty?${q.toString()}`);
  },

  updateLoyaltyConfig: (cfg: LoyaltyConfig) =>
    request<LoyaltyConfig>('/api/intelligence/loyalty-config', { method: 'PATCH', body: JSON.stringify(cfg) }),

  getPurchaseAnalytics: (params: {
    period: IntelPeriod;
    start_date?: string;
    end_date?: string;
    category?: string;
    data_scope?: IntelDataScope;
  }) => {
    const q = new URLSearchParams({ period: params.period, data_scope: params.data_scope || 'auto' });
    if (params.start_date) q.set('start_date', params.start_date);
    if (params.end_date) q.set('end_date', params.end_date);
    if (params.category) q.set('category', params.category);
    return request<PurchaseAnalyticsData>(`/api/intelligence/purchase-analytics?${q.toString()}`);
  },

  listBills: (params: {
    period: IntelPeriod;
    start_date?: string;
    end_date?: string;
    search?: string;
    category?: string;
    payment_status?: string;
    data_scope?: IntelDataScope;
    limit?: number;
  }) => {
    const q = new URLSearchParams({ period: params.period, data_scope: params.data_scope || 'auto' });
    if (params.start_date) q.set('start_date', params.start_date);
    if (params.end_date) q.set('end_date', params.end_date);
    if (params.search) q.set('search', params.search);
    if (params.category) q.set('category', params.category);
    if (params.payment_status) q.set('payment_status', params.payment_status);
    if (params.limit) q.set('limit', String(params.limit));
    return request<{ total: number; is_simulated: boolean; data_label: string; items: IntelBill[] }>(
      `/api/intelligence/bills?${q.toString()}`
    );
  },

  refundBill: (billId: string, refund_amount_inr: number, reason: string) =>
    request<IntelBill>(`/api/intelligence/bills/${billId}/refund`, {
      method: 'POST',
      body: JSON.stringify({ refund_amount_inr, reason }),
    }),

  getPosStatus: () =>
    request<{ connected: boolean; mode: string; notes: string; ingestion_endpoint: string }>('/api/intelligence/pos/status'),

  getDemoDataStatus: () => request<DemoDatasetStatus>('/api/intelligence/demo-data/status'),

  generateDemoData: (body: { seed: number; customer_count: number; months: number; regenerate: boolean }) =>
    request<Record<string, unknown>>('/api/intelligence/demo-data/generate', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  resetDemoData: (confirm: boolean) =>
    request<Record<string, unknown>>('/api/intelligence/demo-data/reset', {
      method: 'POST',
      body: JSON.stringify({ confirm }),
    }),
};
