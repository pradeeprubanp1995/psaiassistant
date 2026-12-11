import hashlib
import hmac
import io
import json
import logging
from datetime import date, datetime, timedelta
from typing import Literal
import httpx
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from . import rag
from .catalog import (
    AssistantAnswerError,
    CatalogExtractionError,
    CatalogExtractionUnavailable,
    answer_catalog_question,
    answer_erp_question,
    extract_catalog_items,
)
from .security import RateLimitMiddleware, SecurityHeadersMiddleware
from .auth import (
    SESSION_COOKIE,
    SESSION_DAYS,
    AuthIdentity,
    create_auth_session,
    hash_password,
    optional_identity,
    require_admin,
    require_user,
    verify_password,
)
from .config import settings as s
from .db import get_db
from .models import (
    Appointment,
    AssistantConversation,
    AssistantMessage,
    AuditLog,
    AuthSession,
    CatalogItem,
    CatalogSelection,
    Customer,
    Document,
    Enquiry,
    Followup,
    Message,
    NotificationDelivery,
    Order,
    OrderFreeItem,
    OrderItem,
    StockBrand,
    StockCategory,
    StockItem,
    User,
)
from .stock import (
    StockImportError,
    StockItemIn,
    StockItemUpdate,
    build_stock_workbook,
    parse_stock_file,
)
from .service import free_slots
from .reports import (
    build_report_csv,
    build_report_excel,
    build_report_payload,
    build_report_pdf,
)
from .notifications import (
    low_stock_notification_text,
    order_notification_text,
    queue_notification,
)
from .tasks import process_incoming
from .wa import send_whatsapp


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = FastAPI(title="psAIAssistant")
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)

@app.get("/health")
def health(): return {"ok": True}

@app.get("/api/health")
def api_health(): return {"ok": True}


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=120)
    email: str = Field(default="", max_length=255)
    phone: str = Field(default="", max_length=32)


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=128)
    role: Literal["admin", "user"]


class UserUpdateIn(BaseModel):
    active: bool


class CatalogItemIn(BaseModel):
    kind: Literal["product", "service"]
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    price: float | None = Field(default=None, ge=0)
    stock_quantity: int | None = Field(default=None, ge=0)
    stock_unit: str = Field(default="units", max_length=40)
    active: bool = True


class CatalogItemUpdate(BaseModel):
    kind: Literal["product", "service"] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    price: float | None = Field(default=None, ge=0)
    stock_quantity: int | None = Field(default=None, ge=0)
    stock_unit: str | None = Field(default=None, max_length=40)
    active: bool | None = None


class CatalogSelectionIn(BaseModel):
    catalog_item_id: int = Field(gt=0)
    note: str = Field(default="", max_length=1000)


class CatalogSelectionUpdate(BaseModel):
    status: Literal["new", "contacted", "closed"]


class AssistantMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    catalog_item_id: int | None = Field(default=None, gt=0)


class AssistantStatusUpdate(BaseModel):
    status: Literal["open", "needs_human", "closed"]


class AssistantReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class OrderItemIn(BaseModel):
    stock_item_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=100000)


class OrderIn(BaseModel):
    items: list[OrderItemIn] = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=1000)


class OrderStatusUpdate(BaseModel):
    status: Literal["pending", "confirmed", "rejected", "packed", "delivered", "cancelled"]
    profit_mode: Literal["amount", "percent"] | None = None
    profit_value: float | None = Field(default=None, ge=0)
    free_items: list[OrderItemIn] = Field(default_factory=list, max_length=100)


class StockBrandIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class StockBrandUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    active: bool | None = None


class StockCategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class StockCategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    active: bool | None = None


def _set_session_cookie(response: Response, token: str):
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=s.app_env.strip().lower() in {"prod", "production"},
        samesite="lax",
        max_age=SESSION_DAYS * 24 * 60 * 60,
        path="/",
    )


def _identity_summary(identity: AuthIdentity) -> dict:
    return {
        "role": identity.role,
        "username": identity.username,
        "display_name": identity.display_name,
    }


def _user_summary(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "email": user.email,
        "phone": user.phone,
        "role": user.role,
        "active": user.active,
        "created_at": user.created_at,
    }


def _audit_summary(entry: AuditLog) -> dict:
    return {
        "id": entry.id,
        "actor_user_id": entry.actor_user_id,
        "actor_username": entry.actor_username,
        "actor_role": entry.actor_role,
        "action": entry.action,
        "entity_type": entry.entity_type,
        "entity_id": entry.entity_id,
        "details": entry.details,
        "ip_address": entry.ip_address,
        "user_agent": entry.user_agent,
        "created_at": entry.created_at,
    }


def _notification_summary(delivery: NotificationDelivery) -> dict:
    return {
        "id": delivery.id,
        "channel": delivery.channel,
        "event": delivery.event,
        "recipient": delivery.recipient,
        "subject": delivery.subject,
        "status": delivery.status,
        "attempts": delivery.attempts,
        "error": delivery.error,
        "related_entity_type": delivery.related_entity_type,
        "related_entity_id": delivery.related_entity_id,
        "created_at": delivery.created_at,
        "sent_at": delivery.sent_at,
    }


def _record_audit(
    db,
    request: Request,
    identity: AuthIdentity | None,
    action: str,
    entity_type: str,
    entity_id: int | str = "",
    details: dict | None = None,
):
    db.add(AuditLog(
        actor_user_id=identity.user_id if identity else None,
        actor_username=identity.username if identity else "",
        actor_role=identity.role if identity else "anonymous",
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        details=details or {},
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent", "")[:255],
    ))


def _catalog_summary(item: CatalogItem) -> dict:
    return {
        "id": item.id,
        "kind": item.kind,
        "name": item.name,
        "description": item.description,
        "price": item.price,
        "stock_quantity": item.stock_quantity,
        "stock_unit": item.stock_unit,
        "active": item.active,
        "source_document_id": item.source_document_id,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def _selection_summary(selection: CatalogSelection) -> dict:
    return {
        "id": selection.id,
        "user": {
            "id": selection.user.id,
            "username": selection.user.username,
            "display_name": selection.user.display_name,
        },
        "item": _catalog_summary(selection.catalog_item),
        "note": selection.note,
        "status": selection.status,
        "created_at": selection.created_at,
        "updated_at": selection.updated_at,
    }


def _assistant_message_summary(message: AssistantMessage) -> dict:
    return {
        "id": message.id,
        "role": message.role,
        "text": message.text,
        "created_at": message.created_at,
    }


def _assistant_conversation_summary(conversation: AssistantConversation) -> dict:
    return {
        "id": conversation.id,
        "user": {
            "id": conversation.user.id,
            "username": conversation.user.username,
            "display_name": conversation.user.display_name,
        },
        "status": conversation.status,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
        "last_message_at": conversation.last_message_at,
    }


def _stock_summary(item: StockItem) -> dict:
    available = item.in_hand_quantity - item.reserved_quantity
    if available <= 0:
        status = "out_of_stock"
    elif available <= item.reorder_level:
        status = "low_stock"
    else:
        status = "in_stock"
    return {
        "id": item.id,
        "sku": item.sku,
        "brand": item.brand,
        "category": item.category,
        "name": item.name,
        "description": item.description,
        "unit": item.unit,
        "cost_price": item.cost_price,
        "selling_price": item.selling_price,
        "in_hand": item.in_hand_quantity,
        "reserved": item.reserved_quantity,
        "available": available,
        "sold": item.sold_quantity,
        "reorder_level": item.reorder_level,
        "status": status,
        "active": item.active,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def _queue_order_notifications(
    db,
    user: User,
    order: Order,
    event: str,
    total: float | None = None,
):
    subject, body = order_notification_text(
        event,
        order.id,
        order.status,
        total if total is not None else sum(item.line_total for item in order.items),
    )
    queue_notification(
        db,
        channel="whatsapp",
        event=event,
        recipient=user.phone,
        subject=subject,
        body=body,
        user_id=user.id,
        related_entity_type="order",
        related_entity_id=order.id,
    )
    queue_notification(
        db,
        channel="email",
        event=event,
        recipient=user.email,
        subject=subject,
        body=body,
        user_id=user.id,
        related_entity_type="order",
        related_entity_id=order.id,
    )


def _queue_low_stock_notifications(db, item: StockItem):
    status = _stock_summary(item)["status"]
    if status not in {"low_stock", "out_of_stock"}:
        return
    subject, body = low_stock_notification_text(
        item.sku,
        item.name,
        item.in_hand_quantity - item.reserved_quantity,
        status,
    )
    queue_notification(
        db,
        channel="whatsapp",
        event="low_stock",
        recipient=s.admin_phone,
        subject=subject,
        body=body,
        related_entity_type="stock_item",
        related_entity_id=item.id,
    )
    queue_notification(
        db,
        channel="email",
        event="low_stock",
        recipient=s.admin_email,
        subject=subject,
        body=body,
        related_entity_type="stock_item",
        related_entity_id=item.id,
    )


def _stock_brand_summary(brand: StockBrand) -> dict:
    return {
        "id": brand.id,
        "name": brand.name,
        "active": brand.active,
        "created_at": brand.created_at,
    }


def _stock_category_summary(category: StockCategory) -> dict:
    return {
        "id": category.id,
        "name": category.name,
        "active": category.active,
        "created_at": category.created_at,
    }


def _order_summary(order: Order) -> dict:
    items = [
        {
            "id": item.id,
            "stock_item_id": item.stock_item_id,
            "sku": item.sku,
            "brand": item.brand,
            "category": item.category,
            "name": item.name,
            "unit": item.unit,
            "quantity": item.quantity,
            "unit_price": item.unit_price,
            "line_total": item.line_total,
        }
        for item in order.items
    ]
    free_items = [
        {
            "id": item.id,
            "stock_item_id": item.stock_item_id,
            "sku": item.sku,
            "brand": item.brand,
            "category": item.category,
            "name": item.name,
            "unit": item.unit,
            "quantity": item.quantity,
            "cost_price": item.cost_price,
        }
        for item in order.free_items
    ]
    return {
        "id": order.id,
        "user": {
            "id": order.user.id,
            "username": order.user.username,
            "display_name": order.user.display_name,
        },
        "status": order.status,
        "note": order.note,
        "items": items,
        "free_items": free_items,
        "subtotal": order.subtotal or sum(item["line_total"] for item in items),
        "profit_mode": order.profit_mode,
        "profit_value": order.profit_value,
        "profit_amount": order.profit_amount,
        "total": order.final_total or sum(item["line_total"] for item in items),
        "created_at": order.created_at,
        "updated_at": order.updated_at,
        "confirmed_at": order.confirmed_at,
    }


def _load_order(db, order_id: int) -> Order | None:
    return db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(
            selectinload(Order.user),
            selectinload(Order.items),
            selectinload(Order.free_items),
        )
    )


def _stock_values(payload: StockItemIn | StockItemUpdate | dict) -> dict:
    values = (
        payload.copy()
        if isinstance(payload, dict)
        else payload.model_dump(exclude_unset=True)
    )
    field_map = {
        "in_hand": "in_hand_quantity",
        "reserved": "reserved_quantity",
        "sold": "sold_quantity",
    }
    return {
        field_map.get(field, field): value
        for field, value in values.items()
    }


def _validate_stock_payload(
    values: dict,
    existing: StockItem | None = None,
    db=None,
):
    for field, value in values.items():
        if value is None:
            raise HTTPException(422, f"{field.replace('_', ' ').title()} cannot be null")
    text_fields = ("sku", "brand", "category", "name", "unit")
    for field in text_fields:
        if field in values:
            values[field] = values[field].strip()
            if not values[field]:
                raise HTTPException(422, f"{field.replace('_', ' ').title()} cannot be blank")
    if "description" in values:
        values["description"] = values["description"].strip()
    if "brand" in values:
        if db is None:
            raise HTTPException(422, "Brand validation requires a database")
        brand = db.scalar(
            select(StockBrand).where(
                func.lower(StockBrand.name) == values["brand"].lower(),
                StockBrand.active == True,  # noqa: E712
            )
        )
        if brand is None:
            raise HTTPException(422, "Brand must be an active configured brand")
        values["brand"] = brand.name
    if "category" in values:
        if db is None:
            raise HTTPException(422, "Category validation requires a database")
        category = db.scalar(
            select(StockCategory).where(
                func.lower(StockCategory.name) == values["category"].lower(),
                StockCategory.active == True,  # noqa: E712
            )
        )
        if category is None:
            raise HTTPException(422, "Category must be an active configured category")
        values["category"] = category.name
    in_hand = values.get("in_hand_quantity", existing.in_hand_quantity if existing else 0)
    reserved = values.get("reserved_quantity", existing.reserved_quantity if existing else 0)
    if reserved > in_hand:
        raise HTTPException(422, "Reserved quantity cannot exceed in-hand quantity")


def _stock_query(
    *,
    brand: str | None = None,
    category: str | None = None,
    status: str | None = None,
    search: str | None = None,
    active: bool | None = None,
):
    query = select(StockItem)
    if brand:
        query = query.where(StockItem.brand == brand)
    if category:
        query = query.where(StockItem.category == category)
    if active is not None:
        query = query.where(StockItem.active == active)
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                StockItem.sku.ilike(term),
                StockItem.name.ilike(term),
                StockItem.category.ilike(term),
                StockItem.description.ilike(term),
            )
        )
    if status:
        available = StockItem.in_hand_quantity - StockItem.reserved_quantity
        if status == "out_of_stock":
            query = query.where(available <= 0)
        elif status == "low_stock":
            query = query.where(available > 0, available <= StockItem.reorder_level)
        elif status == "in_stock":
            query = query.where(available > StockItem.reorder_level)
        else:
            raise HTTPException(422, "Status must be in_stock, low_stock, or out_of_stock")
    return query.order_by(StockItem.brand, StockItem.category, StockItem.name, StockItem.sku)


def _report_range(
    date_from: date | None,
    date_to: date | None,
) -> tuple[datetime, datetime]:
    today = datetime.now().date()
    start_date = date_from or today.replace(day=1)
    end_date = date_to or today
    if start_date > end_date:
        raise HTTPException(422, "From date cannot be after to date")
    if (end_date - start_date).days > 366:
        raise HTTPException(422, "Report range cannot exceed 366 days")
    start = datetime.combine(start_date, datetime.min.time())
    end = datetime.combine(end_date + timedelta(days=1), datetime.min.time())
    return start, end


ORDER_TRANSITIONS = {
    "pending": {"confirmed", "rejected", "cancelled"},
    "confirmed": {"packed", "cancelled"},
    "packed": {"delivered", "cancelled"},
    "rejected": set(),
    "delivered": set(),
    "cancelled": set(),
}


@app.post("/api/auth/register", status_code=201)
def register_user(request: Request, payload: RegisterIn, db=Depends(get_db)):
    username = payload.username.strip().lower()
    if username == s.admin_username.strip().lower():
        raise HTTPException(409, "Username is reserved")
    if db.scalar(select(User.id).where(User.username == username)):
        raise HTTPException(409, "Username already exists")
    user = User(
        username=username,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name.strip(),
        email=payload.email.strip().lower(),
        phone=payload.phone.strip(),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "Username already exists") from error
    db.refresh(user)
    _record_audit(
        db,
        request,
        AuthIdentity(role="user", user_id=user.id, username=user.username),
        "register",
        "user",
        user.id,
    )
    db.commit()
    return _user_summary(user)


@app.post("/api/auth/login")
def login(payload: LoginIn, response: Response, request: Request, db=Depends(get_db)):
    username = payload.username.strip().lower()
    user = None
    if payload.role == "admin":
        admin_password = s.admin_password.encode("utf-8")
        provided_password = payload.password.encode("utf-8")
        if (
            username != s.admin_username.strip().lower()
            or not hmac.compare_digest(provided_password, admin_password)
        ):
            _record_audit(
                db,
                request,
                None,
                "login_failed",
                "auth",
                details={"username": username, "role": payload.role},
            )
            db.commit()
            raise HTTPException(401, "Invalid credentials")
        identity = AuthIdentity(role="admin", username=s.admin_username)
    else:
        user = db.scalar(select(User).where(User.username == username))
        if user is None or not verify_password(payload.password, user.password_hash):
            _record_audit(
                db,
                request,
                None,
                "login_failed",
                "auth",
                details={"username": username, "role": payload.role},
            )
            db.commit()
            raise HTTPException(401, "Invalid credentials")
        if not user.active:
            _record_audit(
                db,
                request,
                AuthIdentity(role="user", user_id=user.id, username=user.username),
                "login_denied",
                "auth",
                user.id,
            )
            db.commit()
            raise HTTPException(403, "Account is disabled")
        identity = AuthIdentity(
            role="user",
            user_id=user.id,
            username=user.username,
            display_name=user.display_name,
        )
    token, _ = create_auth_session(db, user)
    _record_audit(
        db,
        request,
        identity,
        "login",
        "auth",
        identity.user_id or "",
    )
    db.commit()
    _set_session_cookie(response, token)
    return _identity_summary(identity)


@app.get("/api/auth/me")
def auth_me(identity: AuthIdentity | None = Depends(optional_identity)):
    if identity is None:
        raise HTTPException(401, "Authentication required")
    return _identity_summary(identity)


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, db=Depends(get_db)):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        session = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash))
        if session is not None:
            db.delete(session)
            db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/admin/users")
def list_users(_: AuthIdentity = Depends(require_admin), db=Depends(get_db)):
    users = db.scalars(select(User).order_by(User.created_at.desc(), User.id.desc())).all()
    return [_user_summary(user) for user in users]


@app.get("/api/admin/audit")
def list_audit_logs(
    action: str | None = Query(default=None),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    query = select(AuditLog)
    if action:
        query = query.where(AuditLog.action == action)
    entries = db.scalars(
        query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(500)
    ).all()
    return [_audit_summary(entry) for entry in entries]


@app.get("/api/admin/notifications")
def list_notifications(
    status: str | None = Query(default=None),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    query = select(NotificationDelivery)
    if status:
        query = query.where(NotificationDelivery.status == status)
    entries = db.scalars(
        query.order_by(NotificationDelivery.created_at.desc(), NotificationDelivery.id.desc()).limit(500)
    ).all()
    return [_notification_summary(entry) for entry in entries]


@app.post("/api/admin/notifications/{notification_id}/retry")
def retry_notification(
    notification_id: int,
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    delivery = db.get(NotificationDelivery, notification_id)
    if delivery is None:
        raise HTTPException(404, "Notification not found")
    if delivery.status == "sent":
        raise HTTPException(409, "Sent notifications cannot be retried")
    delivery.status = "pending"
    delivery.attempts = 0
    delivery.error = ""
    delivery.sent_at = None
    db.commit()
    db.refresh(delivery)
    return _notification_summary(delivery)


@app.patch("/api/admin/users/{user_id}")
def update_user(
    user_id: int,
    update: UserUpdateIn,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    user.active = update.active
    _record_audit(
        db,
        request,
        identity,
        "user_status_updated",
        "user",
        user.id,
        {"active": update.active},
    )
    db.commit()
    db.refresh(user)
    return _user_summary(user)


@app.get("/api/admin/stock")
def list_stock(
    brand: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    active: bool | None = Query(default=None),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    items = db.scalars(
        _stock_query(
            brand=brand,
            category=category,
            status=status,
            search=search,
            active=active,
        )
    ).all()
    return [_stock_summary(item) for item in items]


@app.get("/api/admin/stock/summary")
def stock_summary(
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    items = db.scalars(select(StockItem)).all()
    summaries = [_stock_summary(item) for item in items]
    return {
        "sku_count": len(summaries),
        "active_sku_count": sum(item["active"] for item in summaries),
        "in_hand": sum(item["in_hand"] for item in summaries),
        "available": sum(item["available"] for item in summaries),
        "reserved": sum(item["reserved"] for item in summaries),
        "sold": sum(item["sold"] for item in summaries),
        "low_stock": sum(item["status"] == "low_stock" for item in summaries),
        "out_of_stock": sum(item["status"] == "out_of_stock" for item in summaries),
        "stock_cost_value": sum(item["cost_price"] * item["in_hand"] for item in summaries),
        "stock_retail_value": sum(
            item["selling_price"] * item["in_hand"] for item in summaries
        ),
    }


@app.post("/api/admin/stock", status_code=201)
def create_stock_item(
    item_in: StockItemIn,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    values = _stock_values(item_in)
    _validate_stock_payload(values, db=db)
    if db.scalar(select(StockItem.id).where(func.lower(StockItem.sku) == values["sku"].lower())):
        raise HTTPException(409, "SKU already exists")
    item = StockItem(**values)
    db.add(item)
    try:
        db.flush()
        _record_audit(
            db,
            request,
            identity,
            "stock_created",
            "stock_item",
            item.id,
            {"sku": item.sku, "brand": item.brand},
        )
        _queue_low_stock_notifications(db, item)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "SKU already exists") from error
    db.refresh(item)
    return _stock_summary(item)


@app.patch("/api/admin/stock/{item_id}")
def update_stock_item(
    item_id: int,
    item_in: StockItemUpdate,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    item = db.get(StockItem, item_id)
    if item is None:
        raise HTTPException(404, "Stock item not found")
    values = _stock_values(item_in)
    if not values:
        raise HTTPException(422, "Provide at least one stock field to update")
    _validate_stock_payload(values, item, db)
    if "sku" in values:
        duplicate = db.scalar(
            select(StockItem.id).where(
                func.lower(StockItem.sku) == values["sku"].lower(),
                StockItem.id != item.id,
            )
        )
        if duplicate is not None:
            raise HTTPException(409, "SKU already exists")
    for field, value in values.items():
        setattr(item, field, value)
    try:
        _queue_low_stock_notifications(db, item)
        _record_audit(
            db,
            request,
            identity,
            "stock_updated",
            "stock_item",
            item.id,
            {"changes": values},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "SKU already exists") from error
    db.refresh(item)
    return _stock_summary(item)


@app.post("/api/admin/stock/import")
async def import_stock(
    request: Request,
    file: UploadFile = File(...),
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(413, "Stock file must be 10 MB or smaller")
    try:
        rows = parse_stock_file(file.filename or "", content)
    except StockImportError as error:
        raise HTTPException(
            422,
            f"Stock import failed for '{file.filename or 'unnamed file'}': {error}",
        ) from error

    seen_skus = set()
    for row_number, row in enumerate(rows, 2):
        sku = row["sku"].lower()
        if sku in seen_skus:
            raise HTTPException(
                422,
                f"Stock import failed for '{file.filename or 'unnamed file'}', "
                f"row {row_number}: duplicate SKU '{row['sku']}' appears more than once",
            )
        seen_skus.add(sku)
        try:
            _validate_stock_payload(row, db=db)
        except HTTPException as error:
            raise HTTPException(
                422,
                f"Stock import failed for '{file.filename or 'unnamed file'}', "
                f"row {row_number}: {error.detail}",
            ) from error

    created = 0
    updated = 0
    try:
        for row in rows:
            values = _stock_values(row)
            item = db.scalar(
                select(StockItem).where(func.lower(StockItem.sku) == row["sku"].lower())
            )
            if item is None:
                item = StockItem(**values)
                db.add(item)
                db.flush()
                created += 1
            else:
                for field, value in values.items():
                    setattr(item, field, value)
                updated += 1
            _queue_low_stock_notifications(db, item)
        _record_audit(
            db,
            request,
            identity,
            "stock_imported",
            "stock_item",
            details={
                "filename": file.filename or "",
                "created": created,
                "updated": updated,
                "total": len(rows),
            },
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "Stock import conflicts with an existing SKU") from error
    return {"created": created, "updated": updated, "total": len(rows)}


@app.get("/api/admin/stock/template.xlsx")
def download_stock_template(_: AuthIdentity = Depends(require_admin)):
    content = build_stock_workbook([])
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="stock-template.xlsx"'},
    )


@app.get("/api/admin/stock/export.xlsx")
def export_stock(
    brand: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    active: bool | None = Query(default=None),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    items = db.scalars(
        _stock_query(
            brand=brand,
            category=category,
            status=status,
            search=search,
            active=active,
        )
    ).all()
    content = build_stock_workbook([_stock_summary(item) for item in items])
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="stock-export.xlsx"'},
    )


@app.get("/api/admin/reports")
def get_reports(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    start, end = _report_range(date_from, date_to)
    return build_report_payload(db, start, end)


@app.get("/api/admin/reports/orders")
def get_report_orders(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    customer: str | None = Query(default=None),
    brand: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    min_quantity: int | None = Query(default=None, ge=1),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    start, end = _report_range(date_from, date_to)
    query = (
        select(Order)
        .where(Order.created_at >= start, Order.created_at < end)
        .options(selectinload(Order.user), selectinload(Order.items))
    )
    if status:
        if status not in ORDER_TRANSITIONS:
            raise HTTPException(422, "Invalid order status")
        query = query.where(Order.status == status)
    if customer:
        term = f"%{customer.strip()}%"
        query = query.join(Order.user).where(
            or_(
                User.username.ilike(term),
                User.display_name.ilike(term),
            )
        )
    orders = db.scalars(query.order_by(Order.created_at.desc(), Order.id.desc())).all()
    rows = []
    for order in orders:
        matching_items = [
            item
            for item in order.items
            if (not brand or item.brand == brand)
            and (not category or item.category == category)
            and (min_quantity is None or item.quantity >= min_quantity)
        ]
        if brand or category or min_quantity is not None:
            if not matching_items:
                continue
        rows.append({
            "order_id": order.id,
            "created_at": order.created_at,
            "customer": order.user.display_name or order.user.username,
            "username": order.user.username,
            "status": order.status,
            "items": [
                {
                    "sku": item.sku,
                    "brand": item.brand,
                    "category": item.category,
                    "name": item.name,
                    "quantity": item.quantity,
                    "unit_price": item.unit_price,
                    "line_total": item.line_total,
                }
                for item in matching_items or order.items
            ],
            "total": order.final_total or sum(item.line_total for item in order.items),
        })
    return rows


@app.get("/api/admin/dashboard")
def get_admin_dashboard(
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    now = datetime.now()
    report = build_report_payload(db, now - timedelta(days=15), now + timedelta(days=1))
    stock_items = db.scalars(select(StockItem)).all()
    low_stock = sum(
        0 < item.in_hand_quantity - item.reserved_quantity <= item.reorder_level
        for item in stock_items
    )
    out_of_stock = sum(
        item.in_hand_quantity - item.reserved_quantity <= 0
        for item in stock_items
    )
    active_users = db.scalar(
        select(func.count(func.distinct(Order.user_id))).where(
            Order.created_at >= now - timedelta(days=15),
            Order.status.in_(("confirmed", "packed", "delivered")),
        )
    ) or 0
    return {
        "period": report["period"],
        "summary": {
            **report["summary"],
            "sold_value": report["summary"]["revenue"],
            "active_users": active_users,
            "low_stock": low_stock,
            "out_of_stock": out_of_stock,
        },
        "brand_sales": report["brand_sales"],
        "top_users": report["top_users"],
    }


@app.get("/api/admin/reports/export.xlsx")
def export_reports_excel(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    start, end = _report_range(date_from, date_to)
    content = build_report_excel(build_report_payload(db, start, end))
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="erp-report.xlsx"'},
    )


@app.get("/api/admin/reports/export.csv")
def export_reports_csv(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    start, end = _report_range(date_from, date_to)
    content = build_report_csv(build_report_payload(db, start, end))
    return StreamingResponse(
        io.BytesIO(content),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="erp-report.csv"'},
    )


@app.get("/api/admin/reports/export.pdf")
def export_reports_pdf(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    start, end = _report_range(date_from, date_to)
    content = build_report_pdf(build_report_payload(db, start, end))
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="erp-report.pdf"'},
    )


@app.get("/api/admin/stock/brands")
def list_admin_stock_brands(
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    brands = db.scalars(
        select(StockBrand).order_by(StockBrand.name)
    ).all()
    return [_stock_brand_summary(brand) for brand in brands]


@app.post("/api/admin/stock/brands", status_code=201)
def create_stock_brand(
    brand_in: StockBrandIn,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    name = brand_in.name.strip()
    if db.scalar(select(StockBrand.id).where(func.lower(StockBrand.name) == name.lower())):
        raise HTTPException(409, "Brand already exists")
    brand = StockBrand(name=name)
    db.add(brand)
    try:
        db.flush()
        _record_audit(
            db,
            request,
            identity,
            "brand_created",
            "stock_brand",
            brand.id,
            {"name": name},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "Brand already exists") from error
    db.refresh(brand)
    return _stock_brand_summary(brand)


@app.patch("/api/admin/stock/brands/{brand_id}")
def update_stock_brand(
    brand_id: int,
    brand_in: StockBrandUpdate,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    brand = db.get(StockBrand, brand_id)
    if brand is None:
        raise HTTPException(404, "Brand not found")
    changes = brand_in.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Provide at least one brand field to update")
    if "name" in changes:
        name = changes["name"]
        if name is None:
            raise HTTPException(422, "Name cannot be null")
        name = name.strip()
        if not name:
            raise HTTPException(422, "Name cannot be blank")
        duplicate = db.scalar(
            select(StockBrand.id).where(
                func.lower(StockBrand.name) == name.lower(),
                StockBrand.id != brand.id,
            )
        )
        if duplicate is not None:
            raise HTTPException(409, "Brand already exists")
        if name != brand.name:
            stock_items = db.scalars(
                select(StockItem).where(StockItem.brand == brand.name)
            ).all()
            for item in stock_items:
                item.brand = name
        changes["name"] = name
    if "active" in changes and changes["active"] is None:
        raise HTTPException(422, "Active cannot be null")
    if changes.get("active") is False:
        in_use = db.scalar(
            select(StockItem.id)
            .where(StockItem.brand == brand.name, StockItem.active == True)  # noqa: E712
            .limit(1)
        )
        if in_use is not None:
            raise HTTPException(409, "Disable active stock items before disabling this brand")
    for field, value in changes.items():
        setattr(brand, field, value)
    try:
        _record_audit(
            db,
            request,
            identity,
            "brand_updated",
            "stock_brand",
            brand.id,
            {"changes": changes},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "Brand already exists") from error
    db.refresh(brand)
    return _stock_brand_summary(brand)


@app.get("/api/admin/stock/categories")
def list_admin_stock_categories(
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    categories = db.scalars(
        select(StockCategory).order_by(StockCategory.name)
    ).all()
    return [_stock_category_summary(category) for category in categories]


@app.post("/api/admin/stock/categories", status_code=201)
def create_stock_category(
    category_in: StockCategoryIn,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    name = category_in.name.strip()
    if db.scalar(
        select(StockCategory.id).where(func.lower(StockCategory.name) == name.lower())
    ):
        raise HTTPException(409, "Category already exists")
    category = StockCategory(name=name)
    db.add(category)
    try:
        db.flush()
        _record_audit(
            db,
            request,
            identity,
            "category_created",
            "stock_category",
            category.id,
            {"name": name},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "Category already exists") from error
    db.refresh(category)
    return _stock_category_summary(category)


@app.patch("/api/admin/stock/categories/{category_id}")
def update_stock_category(
    category_id: int,
    category_in: StockCategoryUpdate,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    category = db.get(StockCategory, category_id)
    if category is None:
        raise HTTPException(404, "Category not found")
    changes = category_in.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Provide at least one category field to update")
    if "name" in changes:
        name = changes["name"]
        if name is None:
            raise HTTPException(422, "Name cannot be null")
        name = name.strip()
        if not name:
            raise HTTPException(422, "Name cannot be blank")
        duplicate = db.scalar(
            select(StockCategory.id).where(
                func.lower(StockCategory.name) == name.lower(),
                StockCategory.id != category.id,
            )
        )
        if duplicate is not None:
            raise HTTPException(409, "Category already exists")
        if name != category.name:
            stock_items = db.scalars(
                select(StockItem).where(StockItem.category == category.name)
            ).all()
            for item in stock_items:
                item.category = name
        changes["name"] = name
    if "active" in changes and changes["active"] is None:
        raise HTTPException(422, "Active cannot be null")
    if changes.get("active") is False:
        in_use = db.scalar(
            select(StockItem.id)
            .where(
                StockItem.category == category.name,
                StockItem.active == True,  # noqa: E712
            )
            .limit(1)
        )
        if in_use is not None:
            raise HTTPException(
                409,
                "Disable active stock items before disabling this category",
            )
    for field, value in changes.items():
        setattr(category, field, value)
    try:
        _record_audit(
            db,
            request,
            identity,
            "category_updated",
            "stock_category",
            category.id,
            {"changes": changes},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "Category already exists") from error
    db.refresh(category)
    return _stock_category_summary(category)


@app.get("/api/stock/brands")
def list_user_stock_brands(
    _: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    brands = db.scalars(
        select(StockBrand)
        .where(StockBrand.active == True)  # noqa: E712
        .order_by(StockBrand.name)
    ).all()
    return [_stock_brand_summary(brand) for brand in brands]


@app.get("/api/stock/categories")
def list_user_stock_categories(
    _: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    categories = db.scalars(
        select(StockCategory)
        .where(StockCategory.active == True)  # noqa: E712
        .order_by(StockCategory.name)
    ).all()
    return [_stock_category_summary(category) for category in categories]


@app.get("/api/stock")
def list_user_stock(
    brand: str | None = Query(default=None),
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    _: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    query = select(StockItem).where(
        StockItem.active == True,  # noqa: E712
        StockItem.in_hand_quantity > StockItem.reserved_quantity,
        StockItem.brand.in_(
            select(StockBrand.name).where(StockBrand.active == True)  # noqa: E712
        ),
        StockItem.category.in_(
            select(StockCategory.name).where(StockCategory.active == True)  # noqa: E712
        ),
    )
    if brand:
        query = query.where(StockItem.brand == brand)
    if category:
        query = query.where(StockItem.category == category)
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                StockItem.sku.ilike(term),
                StockItem.name.ilike(term),
                StockItem.category.ilike(term),
            )
        )
    items = db.scalars(
        query.order_by(StockItem.brand, StockItem.category, StockItem.name)
    ).all()
    return [_stock_summary(item) for item in items]


@app.post("/api/orders", status_code=201)
def create_order(
    order_in: OrderIn,
    request: Request,
    identity: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    item_ids = [item.stock_item_id for item in order_in.items]
    if len(item_ids) != len(set(item_ids)):
        raise HTTPException(422, "An item can appear only once in an order")

    stock_items = db.scalars(
        select(StockItem)
        .where(StockItem.id.in_(item_ids))
        .with_for_update()
    ).all()
    stock_by_id = {item.id: item for item in stock_items}
    if len(stock_by_id) != len(item_ids):
        raise HTTPException(404, "One or more stock items were not found")

    quantities = {item.stock_item_id: item.quantity for item in order_in.items}
    for item_id, quantity in quantities.items():
        item = stock_by_id[item_id]
        if not item.active:
            raise HTTPException(409, f"{item.sku} is not active")
        available = item.in_hand_quantity - item.reserved_quantity
        if quantity > available:
            raise HTTPException(409, f"Only {available} of {item.sku} is available")

    order = Order(
        user_id=identity.user_id,
        note=order_in.note.strip(),
        status="pending",
    )
    db.add(order)
    db.flush()
    for item_id, quantity in quantities.items():
        stock_item = stock_by_id[item_id]
        stock_item.reserved_quantity += quantity
        db.add(OrderItem(
            order_id=order.id,
            stock_item_id=stock_item.id,
            sku=stock_item.sku,
            brand=stock_item.brand,
            category=stock_item.category,
            name=stock_item.name,
            unit=stock_item.unit,
            quantity=quantity,
            cost_price=stock_item.cost_price,
            unit_price=stock_item.selling_price,
            line_total=stock_item.selling_price * quantity,
        ))
    order_total = sum(
        stock_by_id[item_id].selling_price * quantity
        for item_id, quantity in quantities.items()
    )
    _queue_order_notifications(
        db,
        db.get(User, identity.user_id),
        order,
        "order_placed",
        order_total,
    )
    _record_audit(
        db,
        request,
        identity,
        "order_created",
        "order",
        order.id,
        {"item_count": len(quantities), "note": order.note},
    )
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "Order could not be created") from error
    created = _load_order(db, order.id)
    return _order_summary(created)


@app.get("/api/orders")
def list_user_orders(
    identity: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    orders = db.scalars(
        select(Order)
        .where(Order.user_id == identity.user_id)
        .options(selectinload(Order.user), selectinload(Order.items))
        .order_by(Order.created_at.desc(), Order.id.desc())
    ).all()
    return [_order_summary(order) for order in orders]


@app.get("/api/orders/analytics")
def get_user_order_analytics(
    identity: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    orders = db.scalars(
        select(Order)
        .where(
            Order.user_id == identity.user_id,
            Order.status.in_(("confirmed", "packed", "delivered")),
        )
        .options(selectinload(Order.items))
    ).all()
    brand_sales = {}
    category_sales = {}
    total_revenue = 0
    total_units = 0
    for order in orders:
        for item in order.items:
            total_revenue += item.line_total
            total_units += item.quantity
            brand = brand_sales.setdefault(
                item.brand,
                {"brand": item.brand, "revenue": 0, "units": 0},
            )
            brand["revenue"] += item.line_total
            brand["units"] += item.quantity
            category = category_sales.setdefault(
                item.category,
                {"category": item.category, "revenue": 0, "units": 0},
            )
            category["revenue"] += item.line_total
            category["units"] += item.quantity
    return {
        "summary": {
            "revenue": round(total_revenue, 2),
            "units": total_units,
            "orders": len(orders),
        },
        "brand_sales": sorted(
            brand_sales.values(),
            key=lambda row: row["revenue"],
            reverse=True,
        ),
        "category_sales": sorted(
            category_sales.values(),
            key=lambda row: row["revenue"],
            reverse=True,
        ),
    }


@app.get("/api/admin/orders")
def list_admin_orders(
    status: str | None = Query(default=None),
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    query = select(Order).options(selectinload(Order.user), selectinload(Order.items))
    if status:
        if status not in ORDER_TRANSITIONS:
            raise HTTPException(422, "Invalid order status")
        query = query.where(Order.status == status)
    orders = db.scalars(query.order_by(Order.created_at.desc(), Order.id.desc())).all()
    return [_order_summary(order) for order in orders]


@app.patch("/api/admin/orders/{order_id}")
def update_order_status(
    order_id: int,
    status_in: OrderStatusUpdate,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    order = _load_order(db, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    next_status = status_in.status
    if order.status == next_status:
        return _order_summary(order)
    previous_status = order.status
    if next_status not in ORDER_TRANSITIONS.get(order.status, set()):
        raise HTTPException(
            409,
            f"Order cannot move from {order.status} to {next_status}",
        )

    item_ids = list({
        *(item.stock_item_id for item in order.items),
        *(item.stock_item_id for item in status_in.free_items),
    })
    stock_items = db.scalars(
        select(StockItem)
        .where(StockItem.id.in_(item_ids))
        .with_for_update()
    ).all()
    stock_by_id = {item.id: item for item in stock_items}
    if len(stock_by_id) != len(item_ids):
        raise HTTPException(409, "A stock item for this order is unavailable")

    if next_status == "confirmed":
        if status_in.free_items:
            free_ids = [item.stock_item_id for item in status_in.free_items]
            if len(free_ids) != len(set(free_ids)):
                raise HTTPException(422, "A free item can appear only once")
        subtotal = sum(item.line_total for item in order.items)
        cost_total = sum(item.cost_price * item.quantity for item in order.items)
        if status_in.profit_mode:
            if status_in.profit_value is None:
                raise HTTPException(422, "Profit value is required")
            if status_in.profit_mode == "percent":
                profit_amount = cost_total * status_in.profit_value / 100
            else:
                profit_amount = status_in.profit_value
            final_total = cost_total + profit_amount
            if final_total < cost_total:
                raise HTTPException(422, "Final selling price cannot be below cost price")
            order.profit_mode = status_in.profit_mode
            order.profit_value = status_in.profit_value
            order.profit_amount = round(profit_amount, 2)
            order.subtotal = round(subtotal, 2)
            order.final_total = round(final_total, 2)
            remaining_profit = round(profit_amount, 2)
            for index, item in enumerate(order.items):
                if index == len(order.items) - 1:
                    item_profit = remaining_profit
                elif cost_total <= 0:
                    item_profit = round(profit_amount / len(order.items), 2)
                    remaining_profit -= item_profit
                else:
                    item_profit = round(
                        profit_amount * item.cost_price * item.quantity / cost_total,
                        2,
                    )
                    remaining_profit -= item_profit
                item.unit_price = round(
                    item.cost_price + item_profit / item.quantity,
                    2,
                )
                item.line_total = round(item.unit_price * item.quantity, 2)
        else:
            if subtotal < cost_total:
                raise HTTPException(
                    422,
                    "Selling total cannot be below total cost price",
                )
            order.subtotal = round(subtotal, 2)
            order.final_total = round(subtotal, 2)
            order.profit_amount = round(subtotal - cost_total, 2)

        for item in order.items:
            stock_item = stock_by_id[item.stock_item_id]
            if stock_item.reserved_quantity < item.quantity:
                raise HTTPException(409, f"Reservation for {item.sku} is invalid")
            stock_item.reserved_quantity -= item.quantity
            stock_item.in_hand_quantity -= item.quantity
            stock_item.sold_quantity += item.quantity
        for free_input in status_in.free_items:
            stock_item = stock_by_id[free_input.stock_item_id]
            available = stock_item.in_hand_quantity - stock_item.reserved_quantity
            if free_input.quantity > available:
                raise HTTPException(
                    409,
                    f"Only {available} free units of {stock_item.sku} are available",
                )
            stock_item.in_hand_quantity -= free_input.quantity
            order.free_items.append(OrderFreeItem(
                stock_item_id=stock_item.id,
                sku=stock_item.sku,
                brand=stock_item.brand,
                category=stock_item.category,
                name=stock_item.name,
                unit=stock_item.unit,
                quantity=free_input.quantity,
                cost_price=stock_item.cost_price,
            ))
        order.confirmed_at = datetime.now()
    elif next_status in {"rejected", "cancelled"} and order.status == "pending":
        for item in order.items:
            stock_item = stock_by_id[item.stock_item_id]
            if stock_item.reserved_quantity < item.quantity:
                raise HTTPException(409, f"Reservation for {item.sku} is invalid")
            stock_item.reserved_quantity -= item.quantity
    elif next_status == "cancelled" and order.status in {"confirmed", "packed"}:
        for item in order.items:
            stock_item = stock_by_id[item.stock_item_id]
            if stock_item.sold_quantity < item.quantity:
                raise HTTPException(409, f"Sold quantity for {item.sku} is invalid")
            stock_item.sold_quantity -= item.quantity
            stock_item.in_hand_quantity += item.quantity
        for item in order.free_items:
            stock_item = stock_by_id[item.stock_item_id]
            stock_item.in_hand_quantity += item.quantity

    order.status = next_status
    try:
        if next_status in {
            "confirmed",
            "packed",
            "delivered",
            "cancelled",
        }:
            _queue_order_notifications(
                db,
                order.user,
                order,
                f"order_{next_status}",
            )
        _record_audit(
            db,
            request,
            identity,
            "order_status_updated",
            "order",
            order.id,
            {"from": previous_status, "to": next_status},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "Order status could not be updated") from error
    updated = _load_order(db, order.id)
    return _order_summary(updated)


@app.get("/api/catalog")
def list_catalog(db=Depends(get_db), _: AuthIdentity = Depends(require_user)):
    items = db.scalars(
        select(CatalogItem)
        .where(CatalogItem.active == True)  # noqa: E712
        .order_by(CatalogItem.kind, CatalogItem.name)
    ).all()
    return [_catalog_summary(item) for item in items]


@app.get("/api/catalog/selections")
def list_user_selections(
    identity: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    selections = db.scalars(
        select(CatalogSelection)
        .where(CatalogSelection.user_id == identity.user_id)
        .options(
            selectinload(CatalogSelection.user),
            selectinload(CatalogSelection.catalog_item),
        )
        .order_by(CatalogSelection.created_at.desc())
    ).all()
    return [_selection_summary(selection) for selection in selections]


@app.post("/api/catalog/selections", status_code=201)
def select_catalog_item(
    selection_in: CatalogSelectionIn,
    identity: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    item = db.get(CatalogItem, selection_in.catalog_item_id)
    if item is None or not item.active:
        raise HTTPException(404, "Catalog item not found")
    if item.kind == "product" and item.stock_quantity == 0:
        raise HTTPException(409, "This product is out of stock")
    selection = CatalogSelection(
        user_id=identity.user_id,
        catalog_item_id=item.id,
        note=selection_in.note.strip(),
    )
    db.add(selection)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "This item has already been selected") from error
    db.refresh(selection)
    selection.user = db.get(User, identity.user_id)
    selection.catalog_item = item
    return _selection_summary(selection)


@app.get("/api/admin/catalog")
def list_admin_catalog(
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    items = db.scalars(
        select(CatalogItem).order_by(CatalogItem.created_at.desc(), CatalogItem.id.desc())
    ).all()
    return [_catalog_summary(item) for item in items]


@app.post("/api/admin/catalog", status_code=201)
def create_catalog_item(
    item_in: CatalogItemIn,
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    if not item_in.name.strip():
        raise HTTPException(422, "Catalog item name cannot be blank")
    item = CatalogItem(
        kind=item_in.kind,
        name=item_in.name.strip(),
        description=item_in.description.strip(),
        price=item_in.price,
        stock_quantity=None if item_in.kind == "service" else item_in.stock_quantity,
        stock_unit=item_in.stock_unit.strip() or "units",
        active=item_in.active,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return _catalog_summary(item)


@app.patch("/api/admin/catalog/{item_id}")
def update_catalog_item(
    item_id: int,
    item_in: CatalogItemUpdate,
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    item = db.get(CatalogItem, item_id)
    if item is None:
        raise HTTPException(404, "Catalog item not found")
    changes = item_in.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Provide at least one catalog field to update")
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(422, "Catalog item name cannot be blank")
    if "description" in changes:
        changes["description"] = changes["description"].strip()
    if "stock_unit" in changes:
        changes["stock_unit"] = changes["stock_unit"].strip() or "units"
    kind = changes.get("kind", item.kind)
    if kind == "service":
        changes["stock_quantity"] = None
    for field, value in changes.items():
        setattr(item, field, value)
    db.commit()
    db.refresh(item)
    return _catalog_summary(item)


@app.get("/api/admin/catalog/selections")
def list_admin_selections(
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    selections = db.scalars(
        select(CatalogSelection)
        .options(
            selectinload(CatalogSelection.user),
            selectinload(CatalogSelection.catalog_item),
        )
        .order_by(CatalogSelection.created_at.desc())
    ).all()
    return [_selection_summary(selection) for selection in selections]


@app.patch("/api/admin/catalog/selections/{selection_id}")
def update_catalog_selection(
    selection_id: int,
    selection_in: CatalogSelectionUpdate,
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    selection = db.scalar(
        select(CatalogSelection)
        .where(CatalogSelection.id == selection_id)
        .options(
            selectinload(CatalogSelection.user),
            selectinload(CatalogSelection.catalog_item),
        )
    )
    if selection is None:
        raise HTTPException(404, "Catalog selection not found")
    selection.status = selection_in.status
    db.commit()
    db.refresh(selection)
    return _selection_summary(selection)


def _user_conversation(db, user_id: int) -> AssistantConversation | None:
    return db.scalar(
        select(AssistantConversation)
        .where(AssistantConversation.user_id == user_id)
        .options(
            selectinload(AssistantConversation.user),
            selectinload(AssistantConversation.messages),
        )
    )


def _catalog_context(db) -> str:
    items = db.scalars(
        select(CatalogItem)
        .where(CatalogItem.active == True)  # noqa: E712
        .order_by(CatalogItem.kind, CatalogItem.name)
        .limit(100)
    ).all()
    return "\n".join(
        (
            f"{item.kind}: {item.name}; description: {item.description or 'not provided'}; "
            f"price: {item.price if item.price is not None else 'not provided'}; "
            f"stock: "
            f"{item.stock_quantity if item.stock_quantity is not None else 'not applicable'} "
            f"{item.stock_unit}"
        )
        for item in items
    )


def _erp_stock_context(db) -> str:
    items = db.scalars(
        select(StockItem)
        .where(
            StockItem.active == True,  # noqa: E712
            StockItem.brand.in_(
                select(StockBrand.name).where(StockBrand.active == True)  # noqa: E712
            ),
            StockItem.category.in_(
                select(StockCategory.name).where(StockCategory.active == True)  # noqa: E712
            ),
        )
        .order_by(StockItem.brand, StockItem.category, StockItem.name)
        .limit(150)
    ).all()
    return "\n".join(
        (
            f"{item.brand} | {item.category} | {item.sku} | {item.name} | "
            f"available: {item.in_hand_quantity - item.reserved_quantity} {item.unit} | "
            f"wholesale_price: {item.selling_price} | status: "
            f"{_stock_summary(item)['status']}"
        )
        for item in items
    )


def _erp_user_order_context(db, user_id: int) -> str:
    orders = db.scalars(
        select(Order)
        .where(Order.user_id == user_id)
        .options(selectinload(Order.items))
        .order_by(Order.created_at.desc())
        .limit(10)
    ).all()
    return "\n".join(
        (
            f"order #{order.id} | status: {order.status} | total: "
            f"{sum(item.line_total for item in order.items)} | items: "
            + ", ".join(
                f"{item.quantity} x {item.sku} ({item.name})"
                for item in order.items
            )
        )
        for order in orders
    )


def _erp_admin_context(db) -> str:
    items = db.scalars(select(StockItem).where(StockItem.active == True)).all()  # noqa: E712
    low_stock = [
        item
        for item in items
        if 0 < item.in_hand_quantity - item.reserved_quantity <= item.reorder_level
    ]
    out_of_stock = [
        item for item in items if item.in_hand_quantity - item.reserved_quantity <= 0
    ]
    pending_count = db.scalar(
        select(func.count(Order.id)).where(Order.status == "pending")
    ) or 0
    recent_orders = db.scalars(
        select(Order)
        .options(selectinload(Order.user), selectinload(Order.items))
        .order_by(Order.created_at.desc())
        .limit(10)
    ).all()
    user_count = db.scalar(select(func.count(User.id))) or 0
    active_user_count = db.scalar(
        select(func.count(User.id)).where(User.active == True)  # noqa: E712
    ) or 0
    report = build_report_payload(
        db,
        datetime.now() - timedelta(days=15),
        datetime.now() + timedelta(days=1),
    )
    lines = [
        f"active_skus: {len(items)}",
        f"total_users: {user_count}",
        f"active_users: {active_user_count}",
        f"low_stock_skus: {len(low_stock)}",
        f"out_of_stock_skus: {len(out_of_stock)}",
        f"pending_orders: {pending_count}",
        "low_stock_details: "
        + (
            ", ".join(
                f"{item.sku} ({item.in_hand_quantity - item.reserved_quantity})"
                for item in low_stock[:20]
            )
            or "none"
        ),
        "out_of_stock_details: "
        + (
            ", ".join(item.sku for item in out_of_stock[:20]) or "none"
        ),
        "recent_orders: "
        + (
            ", ".join(
                f"#{order.id} {order.user.display_name or order.user.username} "
                f"{order.status} {sum(item.line_total for item in order.items)}"
                for order in recent_orders
            )
            or "none"
        ),
        f"last_15_days_sold_value: {report['summary']['revenue']}",
        f"last_15_days_sold_units: {report['summary']['sold_units']}",
        f"last_15_days_average_selling_price: {report['summary']['average_selling_price']}",
        "last_15_days_brand_sales: "
        + (
            ", ".join(
                f"{row['brand']} {row['revenue']} INR ({row['units']} units)"
                for row in report["brand_sales"]
            )
            or "none"
        ),
        "last_15_days_order_status: "
        + ", ".join(
            f"{row['status']} {row['count']}"
            for row in report["order_status"]
        ),
        "last_15_days_stock_status: "
        + ", ".join(
            f"{row['status']} {row['count']}"
            for row in report["stock_status"]
        ),
        "top_3_users: "
        + (
            ", ".join(
                f"{row['customer']} {row['revenue']} INR ({row['orders']} orders)"
                for row in report["top_users"]
            )
            or "none"
        ),
        "customer_activity: "
        + (
            ", ".join(
                f"{row['customer']} {row['revenue']} INR "
                f"({row['orders']} orders, {row['units']} units)"
                for row in report["customer_activity"]
            )
            or "none"
        ),
    ]
    return "\n".join(lines)


@app.get("/api/assistant/conversation")
def get_assistant_conversation(
    identity: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    conversation = _user_conversation(db, identity.user_id)
    if conversation is None:
        return {"conversation": None, "messages": []}
    return {
        "conversation": _assistant_conversation_summary(conversation),
        "messages": [
            _assistant_message_summary(message) for message in conversation.messages
        ],
    }


@app.post("/api/assistant/messages")
def send_assistant_message(
    message_in: AssistantMessageIn,
    identity: AuthIdentity = Depends(require_user),
    db=Depends(get_db),
):
    text = message_in.text.strip()
    if not text:
        raise HTTPException(422, "Message cannot be blank")
    conversation = _user_conversation(db, identity.user_id)
    if conversation is None:
        conversation = AssistantConversation(user_id=identity.user_id)
        db.add(conversation)
        db.flush()
        conversation.user = db.get(User, identity.user_id)
        conversation.messages = []
    elif conversation.status == "closed":
        conversation.status = "open"

    selected_item = None
    if message_in.catalog_item_id is not None:
        selected_item = db.get(CatalogItem, message_in.catalog_item_id)
        if selected_item is None or not selected_item.active:
            raise HTTPException(404, "Catalog item not found")

    now = datetime.now()
    db.add(AssistantMessage(
        conversation_id=conversation.id,
        role="user",
        text=text,
        created_at=now,
    ))
    try:
        answer = answer_erp_question(
            text,
            scope=f"customer user_id={identity.user_id}",
            stock_context=_erp_stock_context(db),
            order_context=_erp_user_order_context(db, identity.user_id),
            catalog_context=_catalog_context(db),
            pdf_context="\n---\n".join(rag.search(db, text, k=4)),
            selected_item=(
                f"{selected_item.kind}: {selected_item.name}; "
                f"description: {selected_item.description or 'not provided'}; "
                f"price: {selected_item.price if selected_item.price is not None else 'not provided'}; "
                f"stock: "
                f"{selected_item.stock_quantity if selected_item.stock_quantity is not None else 'not applicable'} "
                f"{selected_item.stock_unit}"
                if selected_item
                else ""
            ),
        )
    except AssistantAnswerError as error:
        raise HTTPException(422, str(error)) from error
    except httpx.HTTPError as error:
        raise HTTPException(502, "Assistant service is unavailable") from error

    assistant_message = AssistantMessage(
        conversation_id=conversation.id,
        role="assistant",
        text=answer["reply"],
    )
    if answer["needs_human"]:
        conversation.status = "needs_human"
    conversation.last_message_at = datetime.now()
    db.add(assistant_message)
    db.commit()
    db.refresh(assistant_message)
    return {
        "conversation": _assistant_conversation_summary(conversation),
        "message": _assistant_message_summary(assistant_message),
    }


@app.post("/api/admin/assistant/query")
def query_admin_assistant(
    query: AssistantReplyIn,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    text = query.text.strip()
    if not text:
        raise HTTPException(422, "Question cannot be blank")
    try:
        answer = answer_erp_question(
            text,
            scope="admin",
            stock_context=_erp_stock_context(db),
            order_context=_erp_admin_context(db),
        )
    except AssistantAnswerError as error:
        raise HTTPException(422, str(error)) from error
    except httpx.HTTPError as error:
        raise HTTPException(502, "Assistant service is unavailable") from error
    _record_audit(
        db,
        request,
        identity,
        "assistant_query",
        "assistant",
        details={"needs_human": answer["needs_human"]},
    )
    db.commit()
    return answer


@app.get("/api/admin/assistant/conversations")
def list_assistant_conversations(
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    conversations = db.scalars(
        select(AssistantConversation)
        .options(selectinload(AssistantConversation.user))
        .order_by(
            func.coalesce(AssistantConversation.last_message_at, AssistantConversation.created_at).desc()
        )
        .limit(100)
    ).all()
    return [_assistant_conversation_summary(conversation) for conversation in conversations]


@app.get("/api/admin/assistant/conversations/{conversation_id}")
def get_admin_assistant_conversation(
    conversation_id: int,
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    conversation = db.scalar(
        select(AssistantConversation)
        .where(AssistantConversation.id == conversation_id)
        .options(
            selectinload(AssistantConversation.user),
            selectinload(AssistantConversation.messages),
        )
    )
    if conversation is None:
        raise HTTPException(404, "Assistant conversation not found")
    return {
        "conversation": _assistant_conversation_summary(conversation),
        "messages": [
            _assistant_message_summary(message) for message in conversation.messages
        ],
    }


@app.patch("/api/admin/assistant/conversations/{conversation_id}")
def update_assistant_conversation(
    conversation_id: int,
    status_in: AssistantStatusUpdate,
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    conversation = db.scalar(
        select(AssistantConversation)
        .where(AssistantConversation.id == conversation_id)
        .options(selectinload(AssistantConversation.user))
    )
    if conversation is None:
        raise HTTPException(404, "Assistant conversation not found")
    conversation.status = status_in.status
    db.commit()
    db.refresh(conversation)
    return _assistant_conversation_summary(conversation)


@app.post("/api/admin/assistant/conversations/{conversation_id}/reply")
def reply_to_assistant_conversation(
    conversation_id: int,
    reply_in: AssistantReplyIn,
    _: AuthIdentity = Depends(require_admin),
    db=Depends(get_db),
):
    conversation = db.scalar(
        select(AssistantConversation)
        .where(AssistantConversation.id == conversation_id)
        .options(selectinload(AssistantConversation.user))
    )
    if conversation is None:
        raise HTTPException(404, "Assistant conversation not found")
    text = reply_in.text.strip()
    if not text:
        raise HTTPException(422, "Reply cannot be blank")
    message = AssistantMessage(
        conversation_id=conversation.id,
        role="agent",
        text=text,
    )
    conversation.status = "open"
    conversation.last_message_at = datetime.now()
    db.add(message)
    db.commit()
    db.refresh(message)
    return _assistant_message_summary(message)

# ---- WhatsApp Cloud API webhook ----
@app.get("/webhook/whatsapp")
def verify(request: Request):
    q = request.query_params
    provided_token = q.get("hub.verify_token")
    if provided_token and hmac.compare_digest(
        provided_token.encode("utf-8"), s.wa_verify_token.encode("utf-8")
    ):
        return int(q.get("hub.challenge", 0))
    raise HTTPException(403)

def _verify_wa_signature(raw: bytes, signature: str | None) -> bool:
    """Verify Meta's X-Hub-Signature-256 header so only genuine WhatsApp
    requests are processed. If WA_APP_SECRET isn't configured, verification
    is skipped (logged once) — fine for local testing, NOT fine for a
    public server, since anyone could then forge incoming messages."""
    if not s.wa_app_secret:
        if s.app_env.strip().lower() in {"prod", "production"}:
            return False
        logging.warning("WA_APP_SECRET not set — webhook signature NOT verified. Set it before going live.")
        return True
    if not signature or not signature.startswith("sha256="):
        return False
    expected = hmac.new(s.wa_app_secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.removeprefix("sha256="))

@app.post("/webhook/whatsapp")
async def incoming(request: Request, x_hub_signature_256: str = Header(None)):
    raw = await request.body()
    if not _verify_wa_signature(raw, x_hub_signature_256):
        raise HTTPException(403, "Invalid webhook signature")
    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise HTTPException(400, "Invalid JSON payload") from error
    if not isinstance(body, dict):
        raise HTTPException(400, "Webhook payload must be a JSON object")

    entries = body.get("entry", [])
    if not isinstance(entries, list):
        raise HTTPException(400, "Webhook entry must be a list")
    queued = 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise HTTPException(400, "Webhook entry must be an object")
        changes = entry.get("changes", [])
        if not isinstance(changes, list):
            raise HTTPException(400, "Webhook changes must be a list")
        for change in changes:
            if not isinstance(change, dict):
                raise HTTPException(400, "Webhook change must be an object")
            value = change.get("value", {})
            if not isinstance(value, dict):
                raise HTTPException(400, "Webhook value must be an object")

            contacts = value.get("contacts", [])
            if not isinstance(contacts, list):
                raise HTTPException(400, "Webhook contacts must be a list")
            names = {}
            for contact in contacts:
                if not isinstance(contact, dict) or not isinstance(contact.get("wa_id"), str):
                    raise HTTPException(400, "Webhook contact is invalid")
                profile = contact.get("profile", {})
                if not isinstance(profile, dict):
                    raise HTTPException(400, "Webhook contact profile is invalid")
                name = profile.get("name", "")
                if not isinstance(name, str):
                    raise HTTPException(400, "Webhook contact name is invalid")
                names[contact["wa_id"]] = name

            messages = value.get("messages", [])
            if not isinstance(messages, list):
                raise HTTPException(400, "Webhook messages must be a list")
            for message in messages:
                if not isinstance(message, dict):
                    raise HTTPException(400, "Webhook message must be an object")
                phone = message.get("from")
                message_id = message.get("id")
                message_type = message.get("type")
                if not all(isinstance(item, str) and item for item in (phone, message_id, message_type)):
                    raise HTTPException(400, "Webhook message is missing required fields")

                if message_type == "text":
                    text_payload = message.get("text")
                    if not isinstance(text_payload, dict) or not isinstance(text_payload.get("body"), str):
                        raise HTTPException(400, "Webhook text message is invalid")
                    text = text_payload["body"]
                    force_handoff = False
                else:
                    media_payload = message.get(message_type, {})
                    caption = media_payload.get("caption", "") if isinstance(media_payload, dict) else ""
                    if not isinstance(caption, str):
                        raise HTTPException(400, "Webhook media caption is invalid")
                    text = f"[WhatsApp {message_type} message received; review it in WhatsApp.]"
                    if caption:
                        text += f"\nCaption: {caption}"
                    force_handoff = True

                process_incoming.delay(
                    phone,
                    names.get(phone, ""),
                    text,
                    message_id,
                    force_handoff,
                )
                queued += 1
    return {"ok": True, "queued": queued}

# ---- Dashboard API ----
@app.get("/api/stats", dependencies=[Depends(require_admin)])
def stats(db=Depends(get_db)):
    day = datetime.now() - timedelta(days=1)
    now = datetime.now()
    n = lambda q: db.scalar(q) or 0
    total_enquiries = n(select(func.count(Enquiry.id)))
    converted_enquiries = n(select(func.count(Enquiry.id)).where(Enquiry.status == "converted"))
    return {
        "customers": n(select(func.count(Customer.id))),
        "enquiries_24h": n(select(func.count(Message.id)).where(
            Message.role == "user", Message.created_at >= day
        )),
        "upcoming_appointments": n(select(func.count(Appointment.id)).where(
            Appointment.start >= now, Appointment.status == "booked"
        )),
        "pending_followups": n(select(func.count(Followup.id)).where(Followup.sent == False)),  # noqa: E712
        "overdue_followups": n(select(func.count(Followup.id)).where(
            Followup.sent == False, Followup.due_at <= now
        )),  # noqa: E712
        "new_enquiries": n(select(func.count(Enquiry.id)).where(Enquiry.status == "new")),
        "human_pending": n(select(func.count(Enquiry.id)).where(Enquiry.status == "needs_human")),
        "converted_enquiries": converted_enquiries,
        "conversion_rate_percent": round(
            converted_enquiries * 100 / total_enquiries, 1
        ) if total_enquiries else 0,
        "documents": n(select(func.count(Document.id))),
    }


EnquiryStatus = Literal["new", "open", "needs_human", "follow_up", "converted", "closed"]


class EnquiryUpdate(BaseModel):
    status: EnquiryStatus | None = None
    assigned_to: str | None = Field(default=None, max_length=120)


class StaffReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4096)


class EnquiryFollowupIn(BaseModel):
    kind: Literal["appointment", "service", "payment"] = "service"
    message: str = Field(min_length=1, max_length=4096)
    due_at: datetime


def _enquiry_summary(enquiry: Enquiry) -> dict:
    return {
        "id": enquiry.id,
        "customer_id": enquiry.customer_id,
        "phone": enquiry.customer.phone,
        "name": enquiry.customer.name,
        "status": enquiry.status,
        "assigned_to": enquiry.assigned_to,
        "created_at": enquiry.created_at,
        "updated_at": enquiry.updated_at,
        "last_message_at": enquiry.last_message_at,
    }


def _followup_summary(followup: Followup) -> dict:
    return {
        "id": followup.id,
        "kind": followup.kind,
        "message": followup.message,
        "due_at": followup.due_at,
        "sent": followup.sent,
    }


@app.get("/api/enquiries", dependencies=[Depends(require_admin)])
def list_enquiries(
    status: EnquiryStatus | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db=Depends(get_db),
):
    query = select(Enquiry).options(selectinload(Enquiry.customer))
    count_query = select(func.count(Enquiry.id))
    if status is not None:
        query = query.where(Enquiry.status == status)
        count_query = count_query.where(Enquiry.status == status)

    total = db.scalar(count_query) or 0
    rows = db.scalars(
        query.order_by(
            func.coalesce(Enquiry.last_message_at, Enquiry.created_at).desc(),
            Enquiry.id.desc(),
        ).offset(offset).limit(limit)
    ).all()
    return {
        "items": [_enquiry_summary(enquiry) for enquiry in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/enquiries/{enquiry_id}", dependencies=[Depends(require_admin)])
def get_enquiry(
    enquiry_id: int,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db=Depends(get_db),
):
    enquiry = db.scalar(
        select(Enquiry)
        .where(Enquiry.id == enquiry_id)
        .options(selectinload(Enquiry.customer))
    )
    if enquiry is None:
        raise HTTPException(404, "Enquiry not found")

    message_query = select(Message).where(Message.enquiry_id == enquiry_id)
    message_total = db.scalar(
        select(func.count(Message.id)).where(Message.enquiry_id == enquiry_id)
    ) or 0
    messages = db.scalars(
        message_query.order_by(Message.created_at, Message.id)
        .offset(offset)
        .limit(limit)
    ).all()
    followups = db.scalars(
        select(Followup)
        .where(Followup.enquiry_id == enquiry_id)
        .order_by(Followup.due_at, Followup.id)
        .limit(50)
    ).all()
    return {
        **_enquiry_summary(enquiry),
        "messages": [
            {"id": message.id, "role": message.role, "text": message.text, "at": message.created_at}
            for message in messages
        ],
        "followups": [_followup_summary(followup) for followup in followups],
        "message_total": message_total,
        "limit": limit,
        "offset": offset,
    }


@app.post("/api/enquiries/{enquiry_id}/followups", dependencies=[Depends(require_admin)])
def schedule_enquiry_followup(
    enquiry_id: int,
    followup: EnquiryFollowupIn,
    db=Depends(get_db),
):
    enquiry = db.scalar(
        select(Enquiry)
        .where(Enquiry.id == enquiry_id)
        .options(selectinload(Enquiry.customer))
    )
    if enquiry is None:
        raise HTTPException(404, "Enquiry not found")

    due_at = followup.due_at
    if due_at.tzinfo is not None:
        due_at = due_at.astimezone().replace(tzinfo=None)
    if due_at <= datetime.now():
        raise HTTPException(422, "Follow-up time must be in the future")

    scheduled = Followup(
        customer_id=enquiry.customer_id,
        enquiry_id=enquiry.id,
        kind=followup.kind,
        message=followup.message.strip(),
        due_at=due_at,
    )
    if not scheduled.message:
        raise HTTPException(422, "Follow-up message cannot be blank")
    db.add(scheduled)
    db.commit()
    db.refresh(scheduled)
    return _followup_summary(scheduled)


@app.patch("/api/enquiries/{enquiry_id}", dependencies=[Depends(require_admin)])
def update_enquiry(enquiry_id: int, update: EnquiryUpdate, db=Depends(get_db)):
    enquiry = db.scalar(
        select(Enquiry)
        .where(Enquiry.id == enquiry_id)
        .options(selectinload(Enquiry.customer))
    )
    if enquiry is None:
        raise HTTPException(404, "Enquiry not found")

    changes = update.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Provide a status or assignee to update")
    if "status" in changes:
        if changes["status"] is None:
            raise HTTPException(422, "Status cannot be null")
        enquiry.status = changes["status"]
    if "assigned_to" in changes:
        enquiry.assigned_to = (changes["assigned_to"] or "").strip()

    db.commit()
    return _enquiry_summary(enquiry)


@app.post("/api/enquiries/{enquiry_id}/reply", dependencies=[Depends(require_admin)])
def reply_to_enquiry(enquiry_id: int, reply: StaffReplyIn, db=Depends(get_db)):
    enquiry = db.scalar(
        select(Enquiry)
        .where(Enquiry.id == enquiry_id)
        .options(selectinload(Enquiry.customer))
    )
    if enquiry is None:
        raise HTTPException(404, "Enquiry not found")
    if enquiry.status != "needs_human":
        raise HTTPException(409, "Enquiry must be assigned to human support before replying")

    text = reply.text.strip()
    if not text:
        raise HTTPException(422, "Reply cannot be blank")
    try:
        sent = send_whatsapp(enquiry.customer.phone, text)
    except httpx.HTTPStatusError as error:
        try:
            response_data = error.response.json()
        except ValueError:
            response_data = {}
        meta_error = response_data.get("error", {}) if isinstance(response_data, dict) else {}
        error_code = meta_error.get("code") if isinstance(meta_error, dict) else None
        logging.warning(
            "WhatsApp reply delivery failed for enquiry %s: HTTP %s, Meta error code %s",
            enquiry_id,
            error.response.status_code,
            error_code or "unavailable",
        )
        raise HTTPException(502, "WhatsApp reply could not be sent") from error
    except httpx.HTTPError as error:
        logging.warning(
            "WhatsApp reply delivery failed for enquiry %s due to %s",
            enquiry_id,
            type(error).__name__,
        )
        raise HTTPException(502, "WhatsApp reply could not be sent") from error
    if not sent:
        raise HTTPException(503, "WhatsApp is not configured; reply was not sent")

    message = Message(
        customer_id=enquiry.customer_id,
        enquiry_id=enquiry.id,
        role="agent",
        text=text,
    )
    enquiry.last_message_at = datetime.now()
    db.add(message)
    db.commit()
    db.refresh(message)
    return {"id": message.id, "role": message.role, "text": message.text, "at": message.created_at}


@app.get("/api/appointments", dependencies=[Depends(require_admin)])
def appointments(db=Depends(get_db)):
    rows = db.scalars(select(Appointment).order_by(Appointment.start.desc()).limit(50))
    return [{"id": a.id, "phone": a.customer.phone, "name": a.customer.name, "service": a.service, "start": a.start, "status": a.status} for a in rows]

@app.delete("/api/appointments/{aid}", dependencies=[Depends(require_admin)])
def cancel(aid: int, db=Depends(get_db)):
    a = db.get(Appointment, aid) or (_ for _ in ()).throw(HTTPException(404))
    a.status = "cancelled"; db.commit(); return {"ok": True}

@app.get("/api/slots", dependencies=[Depends(require_admin)])
def slots(date: str, db=Depends(get_db)):
    return free_slots(db, datetime.fromisoformat(date))

@app.get("/api/messages", dependencies=[Depends(require_admin)])
def messages(db=Depends(get_db)):
    rows = db.scalars(select(Message).order_by(Message.id.desc()).limit(50))
    return [{"phone": m.customer.phone, "role": m.role, "text": m.text, "at": m.created_at} for m in rows]

class FollowupIn(BaseModel):
    phone: str
    kind: str = "service"
    message: str
    due_at: datetime

@app.post("/api/followups", dependencies=[Depends(require_admin)])
def add_followup(f: FollowupIn, db=Depends(get_db)):
    c = db.scalar(select(Customer).where(Customer.phone == f.phone)) or Customer(phone=f.phone)
    db.add(c); db.flush()
    db.add(Followup(customer_id=c.id, kind=f.kind, message=f.message, due_at=f.due_at)); db.commit()
    return {"ok": True}

@app.get("/api/followups", dependencies=[Depends(require_admin)])
def followups(db=Depends(get_db)):
    rows = db.scalars(select(Followup).order_by(Followup.due_at.desc()).limit(50))
    return [{
        "phone": f.customer.phone,
        "enquiry_id": f.enquiry_id,
        "kind": f.kind,
        "message": f.message,
        "due_at": f.due_at,
        "sent": f.sent,
    } for f in rows]

@app.post("/api/documents", dependencies=[Depends(require_admin)])
async def upload(file: UploadFile = File(...), db=Depends(get_db)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(415, "Only PDF files are supported")
    data = await file.read()
    if not data:
        raise HTTPException(422, "PDF file is empty")
    try:
        text = rag.extract_pdf_text(data)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    try:
        extracted = extract_catalog_items(text)
    except CatalogExtractionUnavailable:
        extracted = []
        extraction_unavailable = True
    except CatalogExtractionError as error:
        raise HTTPException(422, str(error)) from error
    except httpx.HTTPError as error:
        raise HTTPException(502, "Catalog extraction service is unavailable") from error
    else:
        extraction_unavailable = False

    document, chunks = rag.prepare_pdf_document(db, file.filename, text)
    for entry in extracted:
        existing = db.scalar(
            select(CatalogItem).where(
                func.lower(CatalogItem.name) == entry["name"].lower()
            )
        )
        if existing is None:
            db.add(CatalogItem(
                **entry,
                source_document_id=document.id,
            ))
        else:
            for field, value in entry.items():
                setattr(existing, field, value)
            existing.source_document_id = document.id
            existing.active = True
    db.commit()
    return {
        "chunks": chunks,
        "catalog_items": len(extracted),
        "warning": (
            "PDF indexed, but AI catalog extraction is not configured. Add catalog items manually."
            if extraction_unavailable
            else None
        ),
    }

class ChatIn(BaseModel):
    phone: str = "test"
    text: str

@app.post("/api/test-chat", dependencies=[Depends(require_admin)])
def test_chat(c: ChatIn, db=Depends(get_db)):
    from .service import handle_message
    reply = handle_message(db, c.phone, "Tester", c.text)
    return {"reply": reply or "This enquiry is waiting for a staff reply."}
