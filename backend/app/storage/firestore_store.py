"""Optional Firebase Firestore integration structure (activated via DB_BACKEND=firestore).

Requires `firebase-admin` package and `GOOGLE_APPLICATION_CREDENTIALS` + `FIREBASE_PROJECT_ID`
environment variables. Not used by default so the prototype runs out-of-the-box with SQLite.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import StorageBackend


class FirestoreStorage(StorageBackend):
    """Firestore adapter implementing StorageBackend for cloud SaaS deployments."""

    def __init__(self, project_id: str, credentials_path: str) -> None:
        self._project_id = project_id
        self._credentials_path = credentials_path
        self._db = None

    def initialize(self) -> None:
        try:
            import firebase_admin  # type: ignore
            from firebase_admin import credentials, firestore  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "DB_BACKEND=firestore requires `firebase-admin` installed (`pip install firebase-admin`)."
            ) from exc

        if not self._project_id or not self._credentials_path:
            raise RuntimeError(
                "DB_BACKEND=firestore requires FIREBASE_PROJECT_ID and GOOGLE_APPLICATION_CREDENTIALS env vars."
            )

        if not firebase_admin._apps:
            cred = credentials.Certificate(self._credentials_path)
            firebase_admin.initialize_app(cred, {"projectId": self._project_id})
        self._db = firestore.client()

    def _require_db(self):
        if self._db is None:
            raise RuntimeError("Firestore client not initialized")
        return self._db

    def count_users(self) -> int:
        return sum(1 for _ in self._require_db().collection("users").limit(1000).stream())

    def get_default_restaurant(self) -> Optional[Dict[str, Any]]:
        docs = list(self._require_db().collection("restaurants").limit(1).stream())
        return docs[0].to_dict() if docs else None

    def create_restaurant(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db().collection("restaurants").document(data["id"]).set(data)
        return data

    def update_restaurant(self, restaurant_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        ref = self._require_db().collection("restaurants").document(restaurant_id)
        if updates:
            ref.update(updates)
        return ref.get().to_dict()  # type: ignore[return-value]

    def create_user(self, data: Dict[str, Any]) -> Dict[str, Any]:
        payload = {**data, "email": str(data["email"]).lower()}
        self._require_db().collection("users").document(payload["id"]).set(payload)
        return payload

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        docs = list(self._require_db().collection("users").where("email", "==", email.lower()).limit(1).stream())
        return docs[0].to_dict() if docs else None

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        doc = self._require_db().collection("users").document(user_id).get()
        return doc.to_dict() if doc.exists else None

    def list_users(self, restaurant_id: str) -> List[Dict[str, Any]]:
        docs = self._require_db().collection("users").where("restaurant_id", "==", restaurant_id).stream()
        out = []
        for d in docs:
            item = d.to_dict()
            item.pop("password_hash", None)
            out.append(item)
        return out

    def create_camera(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db().collection("restaurants").document(data["restaurant_id"]).collection("cameras").document(data["id"]).set(data)
        return data

    def list_cameras(self, restaurant_id: str) -> List[Dict[str, Any]]:
        return [d.to_dict() for d in self._require_db().collection("restaurants").document(restaurant_id).collection("cameras").stream()]

    def get_camera(self, restaurant_id: str, camera_id: str) -> Optional[Dict[str, Any]]:
        doc = self._require_db().collection("restaurants").document(restaurant_id).collection("cameras").document(camera_id).get()
        return doc.to_dict() if doc.exists else None

    def update_camera(self, restaurant_id: str, camera_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ref = self._require_db().collection("restaurants").document(restaurant_id).collection("cameras").document(camera_id)
        doc = ref.get()
        if not doc.exists:
            return None
        if updates:
            ref.update(updates)
            doc = ref.get()
        return doc.to_dict()

    def delete_camera(self, restaurant_id: str, camera_id: str) -> bool:
        ref = self._require_db().collection("restaurants").document(restaurant_id).collection("cameras").document(camera_id)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def create_table(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db().collection("restaurants").document(data["restaurant_id"]).collection("tables").document(data["id"]).set(data)
        return data

    def list_tables(self, restaurant_id: str) -> List[Dict[str, Any]]:
        return [d.to_dict() for d in self._require_db().collection("restaurants").document(restaurant_id).collection("tables").stream()]

    def get_table(self, restaurant_id: str, table_id: str) -> Optional[Dict[str, Any]]:
        doc = self._require_db().collection("restaurants").document(restaurant_id).collection("tables").document(table_id).get()
        return doc.to_dict() if doc.exists else None

    def update_table(self, restaurant_id: str, table_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ref = self._require_db().collection("restaurants").document(restaurant_id).collection("tables").document(table_id)
        doc = ref.get()
        if not doc.exists:
            return None
        if updates:
            ref.update(updates)
            doc = ref.get()
        return doc.to_dict()

    def delete_table(self, restaurant_id: str, table_id: str) -> bool:
        ref = self._require_db().collection("restaurants").document(restaurant_id).collection("tables").document(table_id)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def open_occupancy_session(self, data: Dict[str, Any]) -> Dict[str, Any]:
        payload = {"ended_at": None, **data}
        self._require_db().collection("restaurants").document(payload["restaurant_id"]).collection("occupancy_sessions").document(payload["id"]).set(payload)
        return payload

    def close_active_occupancy_session(self, restaurant_id: str, table_id: str, ended_at: str, duration_seconds: int) -> Optional[Dict[str, Any]]:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("occupancy_sessions")
        docs = list(col.where("table_id", "==", table_id).where("ended_at", "==", None).limit(1).stream())
        if not docs:
            return None
        docs[0].reference.update({"ended_at": ended_at, "duration_seconds": duration_seconds})
        return docs[0].reference.get().to_dict()

    def list_occupancy_sessions(self, restaurant_id: str, since_iso: Optional[str] = None) -> List[Dict[str, Any]]:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("occupancy_sessions")
        if since_iso:
            col = col.where("started_at", ">=", since_iso)
        return [d.to_dict() for d in col.stream()]

    def create_waitlist_entry(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db().collection("restaurants").document(data["restaurant_id"]).collection("waitlist").document(data["id"]).set(data)
        return data

    def list_waitlist(self, restaurant_id: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("waitlist")
        if status:
            col = col.where("status", "==", status)
        return [d.to_dict() for d in col.stream()]

    def get_waitlist_entry(self, restaurant_id: str, entry_id: str) -> Optional[Dict[str, Any]]:
        doc = self._require_db().collection("restaurants").document(restaurant_id).collection("waitlist").document(entry_id).get()
        return doc.to_dict() if doc.exists else None

    def update_waitlist_entry(self, restaurant_id: str, entry_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ref = self._require_db().collection("restaurants").document(restaurant_id).collection("waitlist").document(entry_id)
        ref.update(updates)
        doc = ref.get()
        return doc.to_dict() if doc.exists else None

    def create_reservation(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db().collection("restaurants").document(data["restaurant_id"]).collection("reservations").document(data["id"]).set(data)
        return data

    def list_reservations(self, restaurant_id: str) -> List[Dict[str, Any]]:
        return [d.to_dict() for d in self._require_db().collection("restaurants").document(restaurant_id).collection("reservations").stream()]

    def get_reservation(self, restaurant_id: str, reservation_id: str) -> Optional[Dict[str, Any]]:
        doc = self._require_db().collection("restaurants").document(restaurant_id).collection("reservations").document(reservation_id).get()
        return doc.to_dict() if doc.exists else None

    def update_reservation(self, restaurant_id: str, reservation_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ref = self._require_db().collection("restaurants").document(restaurant_id).collection("reservations").document(reservation_id)
        ref.update(updates)
        doc = ref.get()
        return doc.to_dict() if doc.exists else None

    def create_notification(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db().collection("restaurants").document(data["restaurant_id"]).collection("notifications").document(data["id"]).set(data)
        return data

    def list_notifications(self, restaurant_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        docs = self._require_db().collection("restaurants").document(restaurant_id).collection("notifications").limit(limit).stream()
        return [d.to_dict() for d in docs]

    def mark_notification_read(self, restaurant_id: str, notification_id: Optional[str] = None) -> None:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("notifications")
        if notification_id:
            col.document(notification_id).update({"is_read": True})
        else:
            for d in col.where("is_read", "==", False).stream():
                d.reference.update({"is_read": True})

    def record_event(self, data: Dict[str, Any]) -> None:
        self._require_db().collection("restaurants").document(data["restaurant_id"]).collection("events").document(data["id"]).set(data)

    def list_events(self, restaurant_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        docs = self._require_db().collection("restaurants").document(restaurant_id).collection("events").limit(limit).stream()
        return [d.to_dict() for d in docs]

    # ---------- Customer & Business Intelligence ----------

    def get_loyalty_config(self, restaurant_id: str) -> Dict[str, Any]:
        doc = self._require_db().collection("restaurants").document(restaurant_id).get()
        data = doc.to_dict() if doc.exists else {}
        cfg = {"occasional_min": 2, "regular_min": 4, "frequent_min": 7, "dormant_days": 60}
        if isinstance(data, dict) and isinstance(data.get("loyalty_config"), dict):
            cfg.update(data["loyalty_config"])
        return cfg

    def update_loyalty_config(self, restaurant_id: str, config: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db().collection("restaurants").document(restaurant_id).update({"loyalty_config": config})
        return self.get_loyalty_config(restaurant_id)

    def create_customer(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db().collection("restaurants").document(data["restaurant_id"]).collection("customers").document(data["id"]).set(data)
        return dict(data)

    def get_customer(self, restaurant_id: str, customer_id: str) -> Optional[Dict[str, Any]]:
        doc = self._require_db().collection("restaurants").document(restaurant_id).collection("customers").document(customer_id).get()
        return doc.to_dict() if doc.exists else None

    def get_customer_by_phone(
        self, restaurant_id: str, phone_normalized: str, is_demo: bool = False
    ) -> Optional[Dict[str, Any]]:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("customers")
        docs = list(col.where("phone_normalized", "==", phone_normalized).where("is_demo", "==", bool(is_demo)).limit(1).stream())
        return docs[0].to_dict() if docs else None

    def list_customers(self, restaurant_id: str, is_demo: Optional[bool] = None) -> List[Dict[str, Any]]:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("customers")
        if is_demo is not None:
            col = col.where("is_demo", "==", bool(is_demo))
        return [d.to_dict() for d in col.stream()]

    def update_customer(self, restaurant_id: str, customer_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ref = self._require_db().collection("restaurants").document(restaurant_id).collection("customers").document(customer_id)
        ref.update(updates)
        doc = ref.get()
        return doc.to_dict() if doc.exists else None

    def record_customer_consent(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db().collection("restaurants").document(data["restaurant_id"]).collection("customer_consents").document(data["id"]).set(data)
        return dict(data)

    def list_customer_consents(self, restaurant_id: str, customer_id: str) -> List[Dict[str, Any]]:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("customer_consents")
        return [d.to_dict() for d in col.where("customer_id", "==", customer_id).stream()]

    def create_bill(self, bill_data: Dict[str, Any], items_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        rid = bill_data["restaurant_id"]
        self._require_db().collection("restaurants").document(rid).collection("bills").document(bill_data["id"]).set(bill_data)
        for it in items_data:
            self._require_db().collection("restaurants").document(rid).collection("bill_items").document(it["id"]).set(it)
        return dict(bill_data)

    def get_bill(self, restaurant_id: str, bill_id: str) -> Optional[Dict[str, Any]]:
        doc = self._require_db().collection("restaurants").document(restaurant_id).collection("bills").document(bill_id).get()
        return doc.to_dict() if doc.exists else None

    def get_bill_by_pos_external_id(
        self, restaurant_id: str, pos_external_id: str, is_demo: bool = False
    ) -> Optional[Dict[str, Any]]:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("bills")
        docs = list(col.where("pos_external_id", "==", pos_external_id).where("is_demo", "==", bool(is_demo)).limit(1).stream())
        return docs[0].to_dict() if docs else None

    def list_bills(
        self,
        restaurant_id: str,
        is_demo: Optional[bool] = False,
        since_iso: Optional[str] = None,
        until_iso: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("bills")
        if is_demo is not None:
            col = col.where("is_demo", "==", bool(is_demo))
        out = [d.to_dict() for d in col.stream()]
        if since_iso:
            out = [b for b in out if b.get("closed_at", "") >= since_iso]
        if until_iso:
            out = [b for b in out if b.get("closed_at", "") <= until_iso]
        return sorted(out, key=lambda b: b.get("closed_at", ""), reverse=True)

    def list_bill_items(
        self,
        restaurant_id: str,
        is_demo: Optional[bool] = False,
        bill_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("bill_items")
        if is_demo is not None:
            col = col.where("is_demo", "==", bool(is_demo))
        items = [d.to_dict() for d in col.stream()]
        if bill_ids is not None:
            bset = set(bill_ids)
            items = [i for i in items if i.get("bill_id") in bset]
        return items

    def update_bill(self, restaurant_id: str, bill_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ref = self._require_db().collection("restaurants").document(restaurant_id).collection("bills").document(bill_id)
        ref.update(updates)
        doc = ref.get()
        return doc.to_dict() if doc.exists else None

    def unlink_customer_bills(self, restaurant_id: str, customer_id: str) -> int:
        col = self._require_db().collection("restaurants").document(restaurant_id).collection("bills")
        cnt = 0
        for d in col.where("customer_id", "==", customer_id).stream():
            d.reference.update({"customer_id": None})
            cnt += 1
        return cnt

    def record_intelligence_audit(self, data: Dict[str, Any]) -> None:
        self._require_db().collection("restaurants").document(data["restaurant_id"]).collection("intelligence_audit_logs").document(data["id"]).set(data)

    def list_intelligence_audit(self, restaurant_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        docs = self._require_db().collection("restaurants").document(restaurant_id).collection("intelligence_audit_logs").limit(limit).stream()
        return [d.to_dict() for d in docs]

    def bulk_insert_demo_intelligence(
        self,
        restaurant_id: str,
        customers: List[Dict[str, Any]],
        consents: List[Dict[str, Any]],
        bills: List[Dict[str, Any]],
        bill_items: List[Dict[str, Any]],
    ) -> None:
        for c in customers:
            self.create_customer({**c, "restaurant_id": restaurant_id, "is_demo": True})
        for cn in consents:
            self.record_customer_consent({**cn, "restaurant_id": restaurant_id, "is_demo": True})
        for b in bills:
            items = [i for i in bill_items if i["bill_id"] == b["id"]]
            self.create_bill({**b, "restaurant_id": restaurant_id, "is_demo": True}, items)

    def delete_demo_intelligence(self, restaurant_id: str) -> Dict[str, int]:
        counts = {"deleted_bill_items": 0, "deleted_bills": 0, "deleted_consents": 0, "deleted_customers": 0}
        for name, key in [
            ("bill_items", "deleted_bill_items"),
            ("bills", "deleted_bills"),
            ("customer_consents", "deleted_consents"),
            ("customers", "deleted_customers"),
        ]:
            col = self._require_db().collection("restaurants").document(restaurant_id).collection(name)
            for d in col.where("is_demo", "==", True).stream():
                d.reference.delete()
                counts[key] += 1
        return counts

    def count_intelligence_records(self, restaurant_id: str) -> Dict[str, int]:
        custs = self.list_customers(restaurant_id, is_demo=None)
        bills = self.list_bills(restaurant_id, is_demo=None)
        items = self.list_bill_items(restaurant_id, is_demo=None)
        return {
            "genuine_customers": sum(1 for c in custs if not c.get("is_demo")),
            "genuine_bills": sum(1 for b in bills if not b.get("is_demo")),
            "demo_customers": sum(1 for c in custs if c.get("is_demo")),
            "demo_bills": sum(1 for b in bills if b.get("is_demo")),
            "demo_bill_items": sum(1 for i in items if i.get("is_demo")),
        }

    def get_restaurant(self, restaurant_id: str) -> Optional[Dict[str, Any]]:
        doc = self._require_db().collection("restaurants").document(restaurant_id).get()
        return doc.to_dict() if doc.exists else None

    def get_camera_by_id(self, camera_id: str) -> Optional[Dict[str, Any]]:
        for r in self._require_db().collection("restaurants").stream():
            doc = r.reference.collection("cameras").document(camera_id).get()
            if doc.exists:
                return doc.to_dict()
        return None

    def revoke_token(self, jti: str, expires_at: str) -> None:
        self._require_db().collection("revoked_tokens").document(jti).set({"jti": jti, "expires_at": expires_at})

    def is_token_revoked(self, jti: str) -> bool:
        return self._require_db().collection("revoked_tokens").document(jti).get().exists
