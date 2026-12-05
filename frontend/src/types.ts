export type UserRole = 'admin' | 'receptionist';

export type TableStatus = 'AVAILABLE' | 'OCCUPIED' | 'NEEDS_CLEANING' | 'RESERVED';
export type StatusSource = 'AI_CV' | 'MANUAL' | 'DEMO_SIM' | 'SYSTEM';
export type CameraStatus = 'CONNECTED' | 'DISCONNECTED' | 'CONNECTING' | 'ERROR' | 'DEMO';
export type CameraSourceType = 'rtsp' | 'video_file' | 'demo';
export type SystemMode = 'LIVE_CAMERA' | 'DEMO' | 'DEGRADED' | 'IDLE';
export type WaitlistStatus = 'WAITING' | 'READY' | 'SEATED' | 'CANCELLED';
export type ReservationStatus = 'UPCOMING' | 'SEATED' | 'COMPLETED' | 'CANCELLED';

export interface User {
  id: string;
  restaurant_id: string;
  name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface BootstrapStatus {
  initialized: boolean;
  restaurant_name: string | null;
  demo_mode_active: boolean;
}

export interface RestaurantSettings {
  id: string;
  name: string;
  zones: string[];
  occupy_confirm_seconds: number;
  vacate_confirm_seconds: number;
  grace_period_seconds: number;
  auto_needs_cleaning: boolean;
  autonomous_layout_enabled?: boolean;
  yolo_model: string;
  demo_mode_active: boolean;
  privacy_no_video_storage: boolean;
  privacy_no_facial_recognition: boolean;
}

export interface TableRegionPoint {
  x: number;
  y: number;
}

export interface RestaurantTable {
  id: string;
  restaurant_id: string;
  table_number: string;
  capacity: number;
  zone: string;
  floor_x: number;
  floor_y: number;
  floor_w: number;
  floor_h: number;
  camera_id: string | null;
  occupancy_region: TableRegionPoint[] | null;
  status: TableStatus;
  status_source: StatusSource;
  occupied_since: string | null;
  occupancy_duration_seconds: number;
  detected_people_count: number;
  last_status_update: string;
  notes: string;
  is_merged?: boolean;
  constituent_physical_ids?: string[];
  is_auto_detected?: boolean;
  orientation_deg?: number;
  occupancy_uncertain?: boolean;
  layout_state?: string;
}

export interface CameraInfo {
  id: string;
  restaurant_id: string;
  name: string;
  zone: string;
  source_type: CameraSourceType;
  masked_stream_url: string;
  status: CameraStatus;
  is_active: boolean;
  fps_target: number;
  last_frame_at: string | null;
  last_error: string | null;
  assigned_table_count: number;
  cv_running: boolean;
  created_at: string;
}

export interface CameraConnectivityResult {
  camera_id: string;
  connected: boolean;
  status: CameraStatus;
  message: string;
  resolution?: string | null;
  fps?: number | null;
}

export interface WaitlistEntry {
  id: string;
  restaurant_id: string;
  guest_name: string;
  party_size: number;
  preferred_zone: string;
  phone: string;
  notes: string;
  arrived_at: string;
  seated_at: string | null;
  status: WaitlistStatus;
  assigned_table_id: string | null;
  estimated_wait_minutes: number;
  is_prediction: boolean;
  prediction_basis: string;
  matching_available_tables: string[];
}

export interface ReservationItem {
  id: string;
  restaurant_id: string;
  guest_name: string;
  party_size: number;
  reserved_for: string;
  table_id: string | null;
  table_number: string | null;
  preferred_zone: string;
  phone: string;
  notes: string;
  status: ReservationStatus;
  created_at: string;
}

export interface AppNotification {
  id: string;
  restaurant_id: string;
  type: string;
  severity: 'info' | 'success' | 'warning' | 'error';
  title: string;
  message: string;
  table_id: string | null;
  camera_id: string | null;
  is_read: boolean;
  source: StatusSource;
  created_at: string;
}

export interface OverviewMetrics {
  total_tables: number;
  available_tables: number;
  occupied_tables: number;
  cleaning_tables: number;
  reserved_tables: number;
  customers_seated: number;
  customers_waiting: number;
  waiting_parties: number;
  system_mode: SystemMode;
  demo_mode_active: boolean;
  connected_cameras: number;
  total_cameras: number;
  cv_active_cameras: number;
}

export interface AnalyticsData {
  period: string;
  overall_occupancy_pct: number;
  avg_occupancy_duration_minutes: number;
  avg_wait_time_minutes: number;
  customers_served: number;
  total_sessions: number;
  peak_hours: Array<{ hour: string; sessions: number; guests: number }>;
  table_utilization: Array<{
    table_id: string;
    table_number: string;
    zone: string;
    capacity: number;
    sessions: number;
    occupied_minutes: number;
  }>;
  trend_series: Array<{ label: string; sessions: number; guests: number; avg_duration_min: number }>;
  data_note: string;
}

export interface VideoTestRegion {
  table_id: string;
  table_number: string;
  polygon: TableRegionPoint[];
}

export interface TestVideoItem {
  id: string;
  filename: string;
  size_bytes: number;
  width: number;
  height: number;
  fps: number;
  frame_count: number;
  duration_seconds: number;
  uploaded_at: string;
  is_shared?: boolean;
  regions: VideoTestRegion[];
}

export interface VideoTestSessionSnapshot {
  session_id: string;
  video_id: string;
  model_name: string;
  confidence_threshold: number;
  sensitivity: string;
  autonomous_layout?: boolean;
  running: boolean;
  completed: boolean;
  error: string | null;
  frames_processed: number;
  total_frames: number;
  detected_people_last: number;
  detected_people_peak: number;
  avg_confidence: number;
  processing_fps: number;
  avg_latency_ms: number;
  table_avg_latency_ms?: number;
  join_confidence?: number;
  tables: Array<{
    table_id: string;
    table_number: string;
    status: TableStatus;
    people_count: number;
    confidence: number;
    phase: string;
    reason: string;
  }>;
  logical_tables?: RestaurantTable[];
  layout_events?: Array<{
    video_time_seconds: number;
    event_type: string;
    logical_id: string;
    physical_ids: string[];
    reason: string;
  }>;
  timeline: Array<{
    video_time_seconds: number;
    table_id: string;
    table_number: string;
    from_status: string;
    to_status: string;
    people_count: number;
    confidence: number;
    reason: string;
  }>;
  ground_truth_labeled: boolean;
  testing_label: string;
}

// ---------- Customer & Business Intelligence ----------

export type AgeGroup = 'UNDER_18' | '18_24' | '25_39' | '40_59' | '60_PLUS';
export type IntelPeriod =
  | 'today'
  | 'this_week'
  | 'this_month'
  | 'last_month'
  | 'last_3_months'
  | 'last_6_months'
  | 'this_year'
  | 'custom';
export type IntelDataScope = 'auto' | 'genuine' | 'demo';
export type PaymentMethod = 'CASH' | 'CARD' | 'UPI' | 'WALLET' | 'OTHER';
export type PaymentStatus = 'PAID' | 'REFUNDED' | 'PARTIAL_REFUND' | 'PENDING';

export interface LoyaltyConfig {
  occasional_min: number;
  regular_min: number;
  frequent_min: number;
  dormant_days: number;
}

export interface IntelCustomer {
  id: string;
  restaurant_id: string;
  full_name: string;
  phone_normalized: string;
  phone_display: string;
  age_group: AgeGroup | null;
  consent_status: 'GRANTED' | 'WITHDRAWN';
  consent_updated_at: string;
  first_visit_at: string | null;
  last_visit_at: string | null;
  total_visits: number;
  total_spent_inr: number;
  average_bill_inr: number;
  loyalty_tier: string;
  is_demo: boolean;
  created_at: string;
}

export interface IntelBillItem {
  id: string;
  item_name: string;
  category: string;
  quantity: number;
  unit_price_inr: number;
  line_total_inr: number;
}

export interface IntelBill {
  id: string;
  restaurant_id: string;
  bill_number: string;
  table_id: string | null;
  table_number: string | null;
  customer_id: string | null;
  customer_name: string | null;
  customer_phone_display: string | null;
  recorded_age_group: AgeGroup | null;
  party_size: number | null;
  gross_inr: number;
  discount_inr: number;
  tax_inr: number;
  refund_inr: number;
  net_inr: number;
  payment_method: PaymentMethod;
  payment_status: PaymentStatus;
  pos_external_id: string | null;
  pos_source: string;
  closed_at: string;
  is_demo: boolean;
  items: IntelBillItem[];
}

export interface AgeDistributionBlock {
  known_total: number;
  unknown_count: number;
  total_records: number;
  buckets: Array<{
    code: string;
    label: string;
    count: number;
    pct_of_known: number;
    is_unknown: boolean;
  }>;
  unknown_bucket: {
    code: string;
    label: string;
    count: number;
    pct_of_known: null;
    is_unknown: boolean;
  };
  note: string;
}

export interface BusinessOverviewData {
  period: string;
  window_start: string;
  window_end: string;
  is_simulated: boolean;
  data_label: string;
  data_scope: 'genuine' | 'demo';
  financial_metrics: {
    bill_count: number;
    gross_sales_inr: number;
    discounts_inr: number;
    taxes_inr: number;
    refunds_inr: number;
    net_revenue_inr: number;
    average_bill_inr: number;
    highest_bill_inr: number;
    lowest_bill_inr: number;
  };
  customer_metrics: {
    total_identified_customers_historical: number;
    active_identified_customers: number;
    new_identified_customers: number;
    returning_identified_customers: number;
    identified_transactions: number;
    anonymous_transactions: number;
    customers_served_from_bills: number | null;
    party_recorded_bills: number;
    repeat_visit_pct: number;
    avg_spending_per_identified_customer_inr: number;
    tier_summary: Record<string, number>;
  };
  product_metrics: {
    total_items_sold: number;
    avg_items_per_bill: number;
    top_items: Array<{ item_name: string; category: string; quantity: number; revenue_inr: number }>;
    top_categories: Array<{ category: string; quantity: number; revenue_inr: number }>;
  };
  trends: {
    daily_revenue: Array<{ date: string; revenue_inr: number; bills: number }>;
    weekly_revenue: Array<{ week: string; revenue_inr: number; bills: number }>;
  };
  age_demographics: {
    by_unique_active_customers: AgeDistributionBlock;
    by_transactions: AgeDistributionBlock;
  };
  table_operations_integration: {
    note: string;
    total_tables: number;
    total_seating_capacity: number;
    occupancy_sessions_in_period: number;
    avg_occupancy_duration_minutes: number;
    hourly_combined: Array<{
      hour: string;
      bills: number;
      revenue_inr: number;
      occupancy_sessions: number;
      occupancy_guests: number;
    }>;
  };
}

export interface LoyaltyAnalyticsData {
  period: string;
  is_simulated: boolean;
  data_label: string;
  loyalty_config: LoyaltyConfig;
  threshold_descriptions: Record<string, string>;
  period_summary: {
    active_identified_customers: number;
    new_identified_customers: number;
    returning_identified_customers: number;
    repeat_visit_pct: number;
  };
  historical_summary: {
    total_identified_customers: number;
    repeat_visit_pct: number;
    customers_1_visit: number;
    customers_2_3_visits: number;
    customers_4_6_visits: number;
    customers_over_6_visits: number;
    tier_distribution: Record<string, number>;
    avg_visits_per_customer: number;
    avg_spending_per_customer_inr: number;
    avg_days_between_visits: number | null;
  };
  not_returned_recently_count: number;
  not_returned_recently: Array<{
    customer_id: string;
    full_name: string;
    phone_display: string;
    total_visits: number;
    total_spent_inr: number;
    last_visit_at: string | null;
    days_since_last_visit: number;
    loyalty_tier: string;
  }>;
  declining_frequency_count: number;
  declining_frequency_customers: Array<{
    customer_id: string;
    full_name: string;
    phone_display: string;
    total_visits: number;
    historical_avg_gap_days: number;
    days_since_last_visit: number;
    loyalty_tier: string;
  }>;
  returning_customer_top_items: Array<{ item_name: string; category: string; quantity: number; revenue_inr: number }>;
  methodology_note: string;
}

export interface PurchaseAnalyticsData {
  period: string;
  category_filter: string | null;
  available_categories: string[];
  is_simulated: boolean;
  data_label: string;
  financials: BusinessOverviewData['financial_metrics'];
  financial_note: string;
  products: {
    total_items_sold: number;
    avg_items_per_bill: number;
    most_ordered_items: Array<{ item_name: string; category: string; quantity: number; revenue_inr: number }>;
    least_ordered_items: Array<{ item_name: string; category: string; quantity: number; revenue_inr: number }>;
    categories: Array<{ category: string; quantity: number; revenue_inr: number }>;
  };
  revenue_series: {
    daily: Array<{ label: string; revenue_inr: number }>;
    weekly: Array<{ label: string; revenue_inr: number }>;
    monthly: Array<{ label: string; revenue_inr: number }>;
  };
  payment_methods: Array<{ method: string; bills: number; revenue_inr: number }>;
}

export interface DemoDatasetStatus {
  genuine_customers: number;
  genuine_bills: number;
  demo_customers: number;
  demo_bills: number;
  demo_bill_items: number;
  demo_dataset_present: boolean;
  demo_mode_active: boolean;
}
