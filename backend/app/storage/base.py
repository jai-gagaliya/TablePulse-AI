"""Abstract repository interface so SQLite or Firebase Firestore can back the app."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class StorageBackend(ABC):
    """Persistence contract for multi-tenant restaurant operations data."""

    @abstractmethod
    def initialize(self) -> None: ...

    # Bootstrap & Restaurant
    @abstractmethod
    def count_users(self) -> int: ...

    @abstractmethod
    def get_default_restaurant(self) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def get_restaurant(self, restaurant_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def create_restaurant(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def update_restaurant(self, restaurant_id: str, updates: Dict[str, Any]) -> Dict[str, Any]: ...

    # Users
    @abstractmethod
    def create_user(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def list_users(self, restaurant_id: str) -> List[Dict[str, Any]]: ...

    # Cameras
    @abstractmethod
    def create_camera(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def list_cameras(self, restaurant_id: str) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def get_camera(self, restaurant_id: str, camera_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def get_camera_by_id(self, camera_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def update_camera(self, restaurant_id: str, camera_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def delete_camera(self, restaurant_id: str, camera_id: str) -> bool: ...

    # Tables
    @abstractmethod
    def create_table(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def list_tables(self, restaurant_id: str) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def get_table(self, restaurant_id: str, table_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def update_table(self, restaurant_id: str, table_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def delete_table(self, restaurant_id: str, table_id: str) -> bool: ...

    # Occupancy Sessions
    @abstractmethod
    def open_occupancy_session(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def close_active_occupancy_session(self, restaurant_id: str, table_id: str, ended_at: str, duration_seconds: int) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def list_occupancy_sessions(self, restaurant_id: str, since_iso: Optional[str] = None) -> List[Dict[str, Any]]: ...

    # Waitlist
    @abstractmethod
    def create_waitlist_entry(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def list_waitlist(self, restaurant_id: str, status: Optional[str] = None) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def get_waitlist_entry(self, restaurant_id: str, entry_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def update_waitlist_entry(self, restaurant_id: str, entry_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: ...

    # Reservations
    @abstractmethod
    def create_reservation(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def list_reservations(self, restaurant_id: str) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def get_reservation(self, restaurant_id: str, reservation_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def update_reservation(self, restaurant_id: str, reservation_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: ...

    # Notifications & Events
    @abstractmethod
    def create_notification(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def list_notifications(self, restaurant_id: str, limit: int = 50) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def mark_notification_read(self, restaurant_id: str, notification_id: Optional[str] = None) -> None: ...

    @abstractmethod
    def record_event(self, data: Dict[str, Any]) -> None: ...

    @abstractmethod
    def list_events(self, restaurant_id: str, limit: int = 100) -> List[Dict[str, Any]]: ...

    # Customer & Business Intelligence
    @abstractmethod
    def get_loyalty_config(self, restaurant_id: str) -> Dict[str, Any]: ...

    @abstractmethod
    def update_loyalty_config(self, restaurant_id: str, config: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def create_customer(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def get_customer(self, restaurant_id: str, customer_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def get_customer_by_phone(
        self, restaurant_id: str, phone_normalized: str, is_demo: bool = False
    ) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def list_customers(self, restaurant_id: str, is_demo: Optional[bool] = None) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def update_customer(self, restaurant_id: str, customer_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def record_customer_consent(self, data: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def list_customer_consents(self, restaurant_id: str, customer_id: str) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def create_bill(self, bill_data: Dict[str, Any], items_data: List[Dict[str, Any]]) -> Dict[str, Any]: ...

    @abstractmethod
    def get_bill(self, restaurant_id: str, bill_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def get_bill_by_pos_external_id(
        self, restaurant_id: str, pos_external_id: str, is_demo: bool = False
    ) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def list_bills(
        self,
        restaurant_id: str,
        is_demo: Optional[bool] = False,
        since_iso: Optional[str] = None,
        until_iso: Optional[str] = None,
    ) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def list_bill_items(
        self,
        restaurant_id: str,
        is_demo: Optional[bool] = False,
        bill_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def update_bill(self, restaurant_id: str, bill_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def unlink_customer_bills(self, restaurant_id: str, customer_id: str) -> int: ...

    @abstractmethod
    def record_intelligence_audit(self, data: Dict[str, Any]) -> None: ...

    @abstractmethod
    def list_intelligence_audit(self, restaurant_id: str, limit: int = 100) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def bulk_insert_demo_intelligence(
        self,
        restaurant_id: str,
        customers: List[Dict[str, Any]],
        consents: List[Dict[str, Any]],
        bills: List[Dict[str, Any]],
        bill_items: List[Dict[str, Any]],
    ) -> None: ...

    @abstractmethod
    def delete_demo_intelligence(self, restaurant_id: str) -> Dict[str, int]: ...

    @abstractmethod
    def count_intelligence_records(self, restaurant_id: str) -> Dict[str, int]: ...

    # Token Revocation
    @abstractmethod
    def revoke_token(self, jti: str, expires_at: str) -> None: ...

    @abstractmethod
    def is_token_revoked(self, jti: str) -> bool: ...
