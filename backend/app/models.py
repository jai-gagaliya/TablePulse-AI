"""Pydantic domain schemas and API DTOs for TablePulse AI."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class UserRole(str, Enum):
    ADMIN = "admin"
    RECEPTIONIST = "receptionist"


class TableStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    OCCUPIED = "OCCUPIED"
    NEEDS_CLEANING = "NEEDS_CLEANING"
    RESERVED = "RESERVED"


class StatusSource(str, Enum):
    AI_CV = "AI_CV"
    MANUAL = "MANUAL"
    DEMO_SIM = "DEMO_SIM"
    SYSTEM = "SYSTEM"


class CameraStatus(str, Enum):
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    ERROR = "ERROR"
    DEMO = "DEMO"


class CameraSourceType(str, Enum):
    RTSP = "rtsp"
    VIDEO_FILE = "video_file"
    DEMO = "demo"


class WaitlistStatus(str, Enum):
    WAITING = "WAITING"
    READY = "READY"
    SEATED = "SEATED"
    CANCELLED = "CANCELLED"


class ReservationStatus(str, Enum):
    UPCOMING = "UPCOMING"
    SEATED = "SEATED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class NotificationType(str, Enum):
    TABLE_AVAILABLE = "TABLE_AVAILABLE"
    TABLE_OCCUPIED = "TABLE_OCCUPIED"
    NEEDS_CLEANING = "NEEDS_CLEANING"
    CAMERA_DISCONNECTED = "CAMERA_DISCONNECTED"
    CAMERA_RECONNECTED = "CAMERA_RECONNECTED"
    GUEST_READY = "GUEST_READY"
    SYSTEM = "SYSTEM"


class SystemMode(str, Enum):
    LIVE_CAMERA = "LIVE_CAMERA"
    DEMO = "DEMO"
    DEGRADED = "DEGRADED"
    IDLE = "IDLE"


# ---------- Auth & Users ----------

class SetupRequest(BaseModel):
    restaurant_name: str = Field(min_length=2, max_length=100)
    admin_name: str = Field(min_length=2, max_length=80)
    admin_email: str = Field(min_length=3, max_length=120)
    admin_password: str = Field(min_length=6, max_length=128)
    receptionist_name: Optional[str] = Field(default="Front Desk Host", max_length=80)
    receptionist_email: Optional[str] = Field(default=None, max_length=120)
    receptionist_password: Optional[str] = Field(default=None, min_length=6, max_length=128)


class LoginRequest(BaseModel):
    email: str
    password: str


class CreateUserRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=3, max_length=120)
    password: str = Field(min_length=6, max_length=128)
    role: UserRole


class UserPublic(BaseModel):
    id: str
    restaurant_id: str
    name: str
    email: str
    role: UserRole
    is_active: bool
    created_at: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class BootstrapStatusResponse(BaseModel):
    initialized: bool
    restaurant_name: Optional[str] = None
    demo_mode_active: bool = False


# ---------- Restaurant & Settings ----------

class RestaurantSettingsUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    zones: Optional[List[str]] = None
    occupy_confirm_seconds: Optional[float] = Field(default=None, ge=1.0, le=60.0)
    vacate_confirm_seconds: Optional[float] = Field(default=None, ge=2.0, le=120.0)
    grace_period_seconds: Optional[float] = Field(default=None, ge=0.0, le=60.0)
    auto_needs_cleaning: Optional[bool] = None
    autonomous_layout_enabled: Optional[bool] = None
    yolo_model: Optional[str] = Field(default=None, pattern="^yolov8[nsm]\\.pt$")
    privacy_retention_seconds: Optional[int] = Field(default=0, ge=0, le=0)


class RestaurantPublic(BaseModel):
    id: str
    name: str
    zones: List[str]
    occupy_confirm_seconds: float
    vacate_confirm_seconds: float
    grace_period_seconds: float
    auto_needs_cleaning: bool
    autonomous_layout_enabled: bool = True
    yolo_model: str = "yolov8s.pt"
    demo_mode_active: bool
    privacy_no_video_storage: bool = True
    privacy_no_facial_recognition: bool = True


# ---------- Tables ----------

class TableRegionPoint(BaseModel):
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)


class TableCreate(BaseModel):
    table_number: str = Field(min_length=1, max_length=36)
    capacity: int = Field(ge=1, le=32)
    zone: str = Field(default="Main Dining", max_length=60)
    floor_x: float = Field(default=10.0, ge=0.0, le=100.0)
    floor_y: float = Field(default=10.0, ge=0.0, le=100.0)
    floor_w: float = Field(default=12.0, ge=4.0, le=85.0)
    floor_h: float = Field(default=12.0, ge=4.0, le=85.0)
    camera_id: Optional[str] = None
    occupancy_region: Optional[List[TableRegionPoint]] = None


class TableUpdate(BaseModel):
    table_number: Optional[str] = Field(default=None, min_length=1, max_length=36)
    capacity: Optional[int] = Field(default=None, ge=1, le=32)
    zone: Optional[str] = Field(default=None, max_length=60)
    floor_x: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    floor_y: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    floor_w: Optional[float] = Field(default=None, ge=4.0, le=85.0)
    floor_h: Optional[float] = Field(default=None, ge=4.0, le=85.0)
    camera_id: Optional[str] = None
    occupancy_region: Optional[List[TableRegionPoint]] = None
    notes: Optional[str] = None


class TableStatusOverrideRequest(BaseModel):
    status: TableStatus
    notes: Optional[str] = None
    detected_people_count: Optional[int] = Field(default=None, ge=0, le=30)


class TablePublic(BaseModel):
    id: str
    restaurant_id: str
    table_number: str
    capacity: int
    zone: str
    floor_x: float
    floor_y: float
    floor_w: float
    floor_h: float
    camera_id: Optional[str] = None
    occupancy_region: Optional[List[TableRegionPoint]] = None
    status: TableStatus
    status_source: StatusSource
    occupied_since: Optional[str] = None
    occupancy_duration_seconds: int = 0
    detected_people_count: int = 0
    last_status_update: str
    notes: str = ""
    is_merged: bool = False
    constituent_physical_ids: List[str] = Field(default_factory=list)
    is_auto_detected: bool = False
    orientation_deg: float = 0.0
    occupancy_uncertain: bool = False
    layout_state: str = "ACTIVE"


# ---------- Cameras ----------

class CameraCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    zone: str = Field(default="Main Dining", max_length=60)
    source_type: CameraSourceType = CameraSourceType.RTSP
    stream_url: str = Field(min_length=1, max_length=500)
    fps_target: float = Field(default=4.0, ge=0.5, le=15.0)


class CameraUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    zone: Optional[str] = Field(default=None, max_length=60)
    source_type: Optional[CameraSourceType] = None
    stream_url: Optional[str] = Field(default=None, min_length=1, max_length=500)
    fps_target: Optional[float] = Field(default=None, ge=0.5, le=15.0)
    is_active: Optional[bool] = None


class CameraPublic(BaseModel):
    id: str
    restaurant_id: str
    name: str
    zone: str
    source_type: CameraSourceType
    masked_stream_url: str
    status: CameraStatus
    is_active: bool
    fps_target: float
    last_frame_at: Optional[str] = None
    last_error: Optional[str] = None
    assigned_table_count: int = 0
    cv_running: bool = False
    created_at: str


class CameraConnectivityResult(BaseModel):
    camera_id: str
    connected: bool
    status: CameraStatus
    message: str
    resolution: Optional[str] = None
    fps: Optional[float] = None


# ---------- CV Ingest ----------

class CVTableDetection(BaseModel):
    table_id: str
    occupied: bool
    people_count: int = Field(ge=0, le=50)
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = ""


class CVBatchUpdateRequest(BaseModel):
    camera_id: str
    timestamp: str
    frame_width: int = 0
    frame_height: int = 0
    person_boxes: List[List[float]] = Field(default_factory=list)  # normalized [x1, y1, x2, y2, conf]
    tables: List[CVTableDetection]


class CVCameraHealthRequest(BaseModel):
    camera_id: str
    status: CameraStatus
    message: Optional[str] = None
    timestamp: str


class CVLogicalTablePayload(BaseModel):
    logical_id: str
    physical_ids: List[str] = Field(default_factory=list)
    is_merged: bool = False
    layout_state: str = "ACTIVE"
    floor_x: float = Field(ge=0.0, le=100.0)
    floor_y: float = Field(ge=0.0, le=100.0)
    floor_w: float = Field(ge=4.0, le=85.0)
    floor_h: float = Field(ge=4.0, le=85.0)
    orientation_deg: float = 0.0
    capacity: int = Field(ge=1, le=32)
    occupancy_polygon_norm: List[List[float]] = Field(default_factory=list)
    occupancy_uncertain: bool = False
    per_physical_counts: Dict[str, int] = Field(default_factory=dict)
    detected_people_count: int = 0


class CVLayoutUpdateRequest(BaseModel):
    camera_id: str
    timestamp: str
    logical_tables: List[CVLogicalTablePayload]
    events: List[Dict[str, Any]] = Field(default_factory=list)


# ---------- Waitlist ----------

class WaitlistCreate(BaseModel):
    guest_name: str = Field(min_length=1, max_length=100)
    party_size: int = Field(ge=1, le=20)
    preferred_zone: str = Field(default="Any", max_length=60)
    phone: str = Field(default="", max_length=30)
    notes: str = Field(default="", max_length=240)


class WaitlistSeatRequest(BaseModel):
    table_id: str


class WaitlistEntryPublic(BaseModel):
    id: str
    restaurant_id: str
    guest_name: str
    party_size: int
    preferred_zone: str
    phone: str
    notes: str
    arrived_at: str
    seated_at: Optional[str] = None
    status: WaitlistStatus
    assigned_table_id: Optional[str] = None
    estimated_wait_minutes: int
    is_prediction: bool = True
    prediction_basis: str = ""
    matching_available_tables: List[str] = Field(default_factory=list)


# ---------- Reservations ----------

class ReservationCreate(BaseModel):
    guest_name: str = Field(min_length=1, max_length=100)
    party_size: int = Field(ge=1, le=20)
    reserved_for: str
    table_id: Optional[str] = None
    preferred_zone: str = Field(default="Any", max_length=60)
    phone: str = Field(default="", max_length=30)
    notes: str = Field(default="", max_length=240)


class ReservationStatusUpdate(BaseModel):
    status: ReservationStatus
    table_id: Optional[str] = None


class ReservationPublic(BaseModel):
    id: str
    restaurant_id: str
    guest_name: str
    party_size: int
    reserved_for: str
    table_id: Optional[str] = None
    table_number: Optional[str] = None
    preferred_zone: str
    phone: str
    notes: str
    status: ReservationStatus
    created_at: str


# ---------- Notifications ----------

class NotificationPublic(BaseModel):
    id: str
    restaurant_id: str
    type: NotificationType
    severity: str
    title: str
    message: str
    table_id: Optional[str] = None
    camera_id: Optional[str] = None
    is_read: bool
    source: StatusSource
    created_at: str


# ---------- Dashboard & Analytics ----------

class OverviewMetrics(BaseModel):
    total_tables: int
    available_tables: int
    occupied_tables: int
    cleaning_tables: int
    reserved_tables: int
    customers_seated: int
    customers_waiting: int
    waiting_parties: int
    system_mode: SystemMode
    demo_mode_active: bool
    connected_cameras: int
    total_cameras: int
    cv_active_cameras: int


class AnalyticsResponse(BaseModel):
    period: str
    overall_occupancy_pct: float
    avg_occupancy_duration_minutes: float
    avg_wait_time_minutes: float
    customers_served: int
    total_sessions: int
    peak_hours: List[Dict[str, Any]]
    table_utilization: List[Dict[str, Any]]
    trend_series: List[Dict[str, Any]]
    data_note: str


# ---------- Customer & Business Intelligence ----------

class AgeGroup(str, Enum):
    UNDER_18 = "UNDER_18"
    AGE_18_24 = "18_24"
    AGE_25_39 = "25_39"
    AGE_40_59 = "40_59"
    AGE_60_PLUS = "60_PLUS"


class ConsentStatus(str, Enum):
    GRANTED = "GRANTED"
    WITHDRAWN = "WITHDRAWN"


class PaymentMethod(str, Enum):
    CASH = "CASH"
    CARD = "CARD"
    UPI = "UPI"
    WALLET = "WALLET"
    OTHER = "OTHER"


class PaymentStatus(str, Enum):
    PAID = "PAID"
    REFUNDED = "REFUNDED"
    PARTIAL_REFUND = "PARTIAL_REFUND"
    PENDING = "PENDING"


class LoyaltyConfig(BaseModel):
    occasional_min: int = Field(default=2, ge=2, le=10)
    regular_min: int = Field(default=4, ge=3, le=20)
    frequent_min: int = Field(default=7, ge=5, le=50)
    dormant_days: int = Field(default=60, ge=14, le=365)


class CustomerCreateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=6, max_length=32)
    age_group: Optional[AgeGroup] = None
    consent_granted: bool = False
    consent_notes: str = Field(default="", max_length=240)


class CustomerUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    age_group: Optional[AgeGroup] = None
    clear_age_group: bool = False


class ConsentWithdrawRequest(BaseModel):
    reason: str = Field(default="Customer requested consent withdrawal", max_length=240)


class CustomerPublic(BaseModel):
    id: str
    restaurant_id: str
    full_name: str
    phone_normalized: str
    phone_display: str
    age_group: Optional[AgeGroup] = None
    consent_status: ConsentStatus
    consent_updated_at: str
    first_visit_at: Optional[str] = None
    last_visit_at: Optional[str] = None
    total_visits: int = 0
    total_spent_inr: float = 0.0
    average_bill_inr: float = 0.0
    loyalty_tier: str = "New"
    is_demo: bool = False
    created_at: str


class BillItemInput(BaseModel):
    item_name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=80)
    quantity: int = Field(ge=1, le=100)
    unit_price_inr: float = Field(gt=0, le=100000)


class BillCustomerInput(BaseModel):
    customer_name: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)
    age_group: Optional[AgeGroup] = None
    consent_granted: bool = False


class BillCreateRequest(BaseModel):
    table_id: Optional[str] = None
    table_number: Optional[str] = Field(default=None, max_length=40)
    party_size: Optional[int] = Field(default=None, ge=1, le=30)
    items: List[BillItemInput] = Field(min_length=1, max_length=100)
    discount_inr: float = Field(default=0.0, ge=0.0, le=500000)
    tax_rate_pct: float = Field(default=5.0, ge=0.0, le=30.0)
    payment_method: PaymentMethod = PaymentMethod.UPI
    payment_status: PaymentStatus = PaymentStatus.PAID
    customer: Optional[BillCustomerInput] = None
    mark_table_needs_cleaning: bool = False
    mark_table_available: bool = False
    closed_at: Optional[str] = None


class POSBillImportRequest(BillCreateRequest):
    bill_number: Optional[str] = Field(default=None, max_length=60)
    pos_external_id: str = Field(min_length=1, max_length=100)
    pos_source: str = Field(default="POS_IMPORT", max_length=60)


class BillRefundRequest(BaseModel):
    refund_amount_inr: float = Field(gt=0, le=1000000)
    reason: str = Field(default="Customer refund", max_length=240)


class BillItemPublic(BaseModel):
    id: str
    item_name: str
    category: str
    quantity: int
    unit_price_inr: float
    line_total_inr: float


class BillPublic(BaseModel):
    id: str
    restaurant_id: str
    bill_number: str
    table_id: Optional[str] = None
    table_number: Optional[str] = None
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    customer_phone_display: Optional[str] = None
    recorded_age_group: Optional[AgeGroup] = None
    party_size: Optional[int] = None
    gross_inr: float
    discount_inr: float
    tax_inr: float
    refund_inr: float
    net_inr: float
    payment_method: PaymentMethod
    payment_status: PaymentStatus
    pos_external_id: Optional[str] = None
    pos_source: str
    closed_at: str
    is_demo: bool = False
    items: List[BillItemPublic] = Field(default_factory=list)


class DemoDataGenerateRequest(BaseModel):
    seed: int = Field(default=42, ge=1, le=9999999)
    customer_count: int = Field(default=650, ge=500, le=1000)
    months: int = Field(default=4, ge=3, le=6)
    regenerate: bool = False


class DemoDataResetRequest(BaseModel):
    confirm: bool = False
