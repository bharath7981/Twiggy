"""Twiggy Genie FastAPI gateway: auth, REST API, SSE tracking, group orders, weather & MCP mount."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from agent import agent_mode, stream
from config import get_settings
from genie.conversation import (
    create_conversation,
    delete_conversation,
    get_conversation,
    get_messages,
    list_conversations,
    update_conversation,
)
from commerce import (
    CENTERS,
    CommerceError,
    D,
    Diet,
    Profile,
    R,
    TOOL_HANDLERS,
    add_favourite,
    add_group_item,
    add_to_cart,
    cancel_order,
    clear_cart,
    create,
    create_group_order,
    current_order,
    db_info,
    deactivate_group_participant,
    dish_model,
    eligible,
    get_group_order,
    get_menu,
    get_profile,
    get_user_by_email,
    import_group_to_cart,
    invoke_tool,
    is_group_event_authorized,
    issue_for_user,
    join_group_order,
    list_favourites,
    list_orders,
    list_restaurants_summary,
    mcp,
    place_order,
    preference_summary,
    preview_order,
    remove_favourite,
    remove_group_item,
    revoke_group_invitation,
    revoke_session_token,
    set_group_lock,
    set_group_participant_ready,
    uid,
    update_group_item_quantity,
    update_profile,
    verify_session_token,
    view_cart,
)
from weather import fetch_weather, suggest_dishes

remote = mcp.streamable_http_app()

_settings = get_settings()
RATE_LIMIT_PER_MIN = _settings.rate_limit_per_min
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


def _check_rate_limit(key: str) -> bool:
    if RATE_LIMIT_PER_MIN <= 0:
        return True
    now = time.time()
    q = _rate_buckets[key]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= RATE_LIMIT_PER_MIN:
        return False
    q.append(now)
    return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie", version="2.1.0", lifespan=lifespan)

_GROUP_PUBLIC_RE = re.compile(r"^/api/group/[A-Za-z0-9_-]+(?:/(?:join|ready|events|items(?:/\d+)?))?$")
_DUMMY_SALT = "00" * 16
logger = logging.getLogger("twiggy.api")


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_error_handler(_req: Request, exc: SQLAlchemyError):
    logger.exception("Database error: %s", type(exc).__name__)
    return JSONResponse({"detail": "Database operation failed. Please try again."}, 500)


@app.exception_handler(CommerceError)
async def commerce_error_handler(_req: Request, exc: CommerceError):
    return JSONResponse(
        {
            "detail": exc.message,
            "code": exc.code,
            "message": exc.message,
            "details": exc.details,
        },
        400,
    )

PUBLIC_PATHS = {
    "/",
    "/api/login",
    "/api/signup",
    "/api/eval/token",
    "/health",
}


class AuthMiddleware:
    def __init__(self, asgi_app):
        self.app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        req = Request(scope)
        path = scope["path"]

        origin = req.headers.get("origin")
        if origin and origin not in [
            _settings.public_origin,
            "http://" + req.headers.get("host", ""),
            "https://" + req.headers.get("host", ""),
        ]:
            return await JSONResponse({"error": "Origin rejected"}, 403)(
                scope, receive, send
            )

        # Tight allowlist for public pages & shared group order links (excludes /checkout & /api/group)
        is_group_public = bool(
            path.startswith("/group/") or _GROUP_PUBLIC_RE.match(path)
        )
        if path in PUBLIC_PATHS or path.startswith("/static/") or is_group_public:
            return await self.app(scope, receive, send)

        auth_header = req.headers.get("authorization", "")
        token_val = auth_header[7:] if auth_header[:7].lower() == "bearer " else ""
        user_id = verify_session_token(token_val)
        if user_id is None:
            return await JSONResponse(
                {"error": "Bearer token required"},
                401,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)

        ctx = uid.set(user_id)
        try:
            await self.app(scope, receive, send)
        finally:
            uid.reset(ctx)


app.add_middleware(AuthMiddleware)


def _client_ip(request: Request) -> str:
    return request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "unknown"
    )


def _hash_password(password: str, salt: str) -> str:
    return (
        salt
        + ":"
        + hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt),
            n=2**15,
            r=8,
            p=2,
            maxmem=67108864,
        ).hex()
    )


@app.get("/")
def index():
    return FileResponse("static/index.html", headers={"Cache-Control": "no-store"})


@app.get("/group/{group_id}")
def group_page(group_id: str):
    return FileResponse("static/group.html", headers={"Cache-Control": "no-store"})


@app.get("/health")
def health():
    info = db_info()
    mode = agent_mode()
    return {
        "ok": True,
        "status": "ok",
        "database": "postgresql" if info["backend"] == "postgresql" else "sqlite",
        "restaurants": info["restaurants"],
        "dishes": info["dishes"],
        "agent_mode": mode["mode"],
        "db": info,
        "agent": mode,
    }


@app.post("/api/eval/token")
def eval_token(profile: Profile, request: Request):
    if not _check_rate_limit(f"eval:{_client_ip(request)}"):
        raise HTTPException(429, "Too many requests. Try again in a minute.")
    return create(profile)


class LoginBody(BaseModel):
    email: str = Field(min_length=3, max_length=180, pattern=r"^\S+@\S+\.\S+$")
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def _norm_email(cls, v: Any) -> Any:
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("password")
    @classmethod
    def _non_blank_pw(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Password cannot be blank")
        return v


class SignupBody(LoginBody):
    profile: Profile
    display_name: str | None = Field(default=None, max_length=120)


@app.post("/api/signup")
def signup(x: SignupBody, request: Request):
    if not _check_rate_limit(f"auth:{_client_ip(request)}"):
        raise HTTPException(429, "Too many signup attempts. Try again shortly.")
    try:
        return create(
            x.profile,
            x.email.strip().lower(),
            _hash_password(x.password, secrets.token_hex(16)),
            display_name=x.display_name,
        )
    except IntegrityError:
        raise HTTPException(409, "Email already registered")


@app.post("/api/login")
def login(x: LoginBody, request: Request):
    if not _check_rate_limit(f"auth:{_client_ip(request)}"):
        raise HTTPException(429, "Too many login attempts. Try again shortly.")
    row = get_user_by_email(x.email)
    if not row:
        # Equalize timing for unknown emails so response timing does not enumerate accounts.
        _hash_password(x.password, _DUMMY_SALT)
        raise HTTPException(401, "Invalid credentials")
    user_id, stored_hash, is_active = row
    if not secrets.compare_digest(
        stored_hash, _hash_password(x.password, stored_hash.split(":")[0])
    ) or not is_active:
        raise HTTPException(401, "Invalid credentials")
    return issue_for_user(user_id)


@app.post("/api/logout")
def logout(request: Request):
    auth_header = request.headers.get("authorization", "")
    revoke_session_token(auth_header[7:] if auth_header[:7].lower() == "bearer " else "")
    return {"ok": True}


@app.get("/api/profile")
def read_profile():
    return get_profile()


@app.put("/api/profile")
def write_profile(x: Profile, preserve_cart: bool = False):
    return update_profile(x, preserve_cart=preserve_cart)


@app.get("/api/orders")
def order_history():
    return {"orders": list_orders(limit=30)}


@app.get("/api/preferences")
def preferences():
    return preference_summary()


@app.get("/api/restaurants")
def restaurants():
    return {"restaurants": list_restaurants_summary()}


@app.get("/api/restaurants/{restaurant_id}/menu")
def api_get_menu(restaurant_id: str):
    return get_menu(restaurant_id).model_dump()


@app.get("/api/cart")
def api_get_cart():
    return view_cart().model_dump()


class CartAddBody(BaseModel):
    dish_id: str
    quantity: int = 1
    mode: str = "add"
    replace_id: str | None = None
    max_total: int | None = None


class CartPatchBody(BaseModel):
    quantity: int
    max_total: int | None = None


class PlaceOrderBody(BaseModel):
    confirmation_id: str


@app.post("/api/cart/items")
def api_add_cart_item(x: CartAddBody):
    return add_to_cart(
        dish_id=x.dish_id,
        quantity=x.quantity,
        mode=x.mode,  # type: ignore[arg-type]
        replace_id=x.replace_id,
        max_total=x.max_total,
    ).model_dump()


@app.patch("/api/cart/items/{dish_id}")
def api_patch_cart_item(dish_id: str, x: CartPatchBody):
    return add_to_cart(dish_id=dish_id, quantity=x.quantity, mode="set", max_total=x.max_total).model_dump()


@app.delete("/api/cart/items/{dish_id}")
def api_delete_cart_item(dish_id: str):
    return add_to_cart(dish_id=dish_id, quantity=0, mode="set").model_dump()


@app.delete("/api/cart")
def api_clear_cart():
    return clear_cart().model_dump()


@app.post("/api/orders/preview")
def api_preview_order():
    return preview_order().model_dump()


@app.post("/api/orders")
def api_place_order(x: PlaceOrderBody):
    return place_order(confirmation_id=x.confirmation_id).model_dump()


@app.get("/api/orders/{order_id}")
def api_get_order(order_id: str):
    return current_order(order_id).model_dump()


@app.post("/api/orders/{order_id}/cancel")
def api_cancel_order(order_id: str):
    return cancel_order(order_id=order_id).model_dump()


@app.get("/api/suggestions")
async def suggestions():
    p = get_profile()
    lat, lng = (p["lat"], p["lng"]) if p["lat"] is not None else CENTERS[p["city"]]
    wx = await fetch_weather(p["city"], lat, lng)
    return suggest_dishes(p, R, D, wx, eligible, dish_model, limit=4)


# ─────────────────────── Favourites & Group Orders (Bonus + TG-006 Fix) ───────────────────────


class FavouriteBody(BaseModel):
    kind: str = Field(pattern="^(dish|restaurant)$")
    target_id: str = Field(min_length=1, max_length=16)


@app.get("/api/favourites")
def api_list_favourites():
    return {"favourites": list_favourites()}


@app.post("/api/favourites")
def api_add_favourite(x: FavouriteBody):
    return add_favourite(x.kind, x.target_id)  # type: ignore[arg-type]


@app.delete("/api/favourites/{fav_id}")
def api_remove_favourite(fav_id: int):
    if not remove_favourite(fav_id):
        raise HTTPException(404, "Favourite not found")
    return {"ok": True}


class CreateGroupBody(BaseModel):
    restaurant_id: str
    title: str = Field("Group Order", max_length=120)
    spending_limit: int | None = Field(default=None, ge=1, le=500000)


class GroupJoinBody(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
    diet: Diet = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    invite_code: str | None = None


class GroupItemBody(BaseModel):
    participant_name: str = Field(min_length=1, max_length=80)
    dish_id: str
    quantity: int = Field(1, ge=1, le=20)
    diet: Diet = "nonveg"
    allergens: list[str] = Field(default_factory=list)


class GroupItemPatchBody(BaseModel):
    quantity: int = Field(ge=0, le=20)


class GroupReadyBody(BaseModel):
    ready: bool = True


def _optional_user_id(request: Request) -> int | None:
    auth_header = request.headers.get("authorization", "")
    if auth_header[:7].lower() == "bearer ":
        return verify_session_token(auth_header[7:])
    return None


@app.post("/api/group")
def api_create_group(x: CreateGroupBody):
    try:
        return create_group_order(x.restaurant_id, x.title, spending_limit=x.spending_limit)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/group/{group_id}")
def api_get_group(group_id: str, diet: str | None = None, allergens: str = ""):
    try:
        avoid = [a for a in allergens.split(",") if a.strip()]
        return get_group_order(group_id, diet=diet, allergens=avoid)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/group/{group_id}/join")
def api_join_group(group_id: str, x: GroupJoinBody, request: Request):
    try:
        return join_group_order(
            group_id,
            x.display_name,
            diet=x.diet,
            allergens=x.allergens,
            invite_code=x.invite_code,
            actor_user_id=_optional_user_id(request),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/group/{group_id}/items")
def api_add_group_item(group_id: str, x: GroupItemBody, request: Request):
    part_tok = request.headers.get("x-participant-token", "").strip() or None
    try:
        return add_group_item(
            group_id,
            x.participant_name,
            x.dish_id,
            quantity=x.quantity,
            diet=x.diet,
            allergens=x.allergens,
            participant_token=part_tok,
        )
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/group/{group_id}/items/{item_id}")
def api_patch_group_item(group_id: str, item_id: int, x: GroupItemPatchBody, request: Request):
    actor_uid = _optional_user_id(request)
    part_tok = request.headers.get("x-participant-token", "").strip() or None
    if actor_uid is None and not part_tok:
        raise HTTPException(401, "Host bearer token or X-Participant-Token required")
    try:
        return update_group_item_quantity(
            group_id, item_id, x.quantity, actor_user_id=actor_uid, participant_token=part_tok
        )
    except PermissionError as e:
        msg = str(e)
        raise HTTPException(401 if msg.startswith("AUTH_REQUIRED") else 403, msg)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/group/{group_id}/items/{item_id}")
def api_remove_group_item(group_id: str, item_id: int, request: Request):
    actor_uid = _optional_user_id(request)
    part_tok = request.headers.get("x-participant-token", "").strip() or None
    if actor_uid is None and not part_tok:
        raise HTTPException(401, "Host bearer token or X-Participant-Token required")
    try:
        return remove_group_item(group_id, item_id, actor_user_id=actor_uid, participant_token=part_tok)
    except PermissionError as e:
        msg = str(e)
        raise HTTPException(401 if msg.startswith("AUTH_REQUIRED") else 403, msg)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/group/{group_id}/ready")
def api_group_ready(group_id: str, x: GroupReadyBody, request: Request):
    part_tok = request.headers.get("x-participant-token", "").strip()
    if not part_tok:
        raise HTTPException(401, "X-Participant-Token required")
    try:
        return set_group_participant_ready(group_id, part_tok, x.ready)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/group/{group_id}/lock")
def api_group_lock(group_id: str):
    try:
        return set_group_lock(group_id, uid.get(), True)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/group/{group_id}/reopen")
def api_group_reopen(group_id: str):
    try:
        return set_group_lock(group_id, uid.get(), False)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/group/{group_id}/revoke-invite")
def api_group_revoke_invite(group_id: str):
    try:
        return revoke_group_invitation(group_id, uid.get())
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/group/{group_id}/participants/{participant_id}")
def api_group_remove_participant(group_id: str, participant_id: str):
    try:
        return deactivate_group_participant(group_id, uid.get(), participant_id)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/group/{group_id}/events")
async def api_group_events(group_id: str, request: Request):
    actor_uid = _optional_user_id(request)
    part_tok = request.headers.get("x-participant-token", "").strip() or None
    if not is_group_event_authorized(group_id, actor_uid, part_tok):
        raise HTTPException(401, "Authorized host bearer token or X-Participant-Token required")

    async def feed():
        last_ver = None
        while not await request.is_disconnected():
            if not is_group_event_authorized(group_id, actor_uid, part_tok):
                yield 'event: auth_error\ndata: {"error":"Access revoked"}\n\n'
                break
            try:
                snap = get_group_order(group_id)
            except ValueError:
                break
            sig = (snap.get("cart_version"), snap.get("status"), len(snap.get("events", [])))
            if sig != last_ver:
                yield "data: " + json.dumps({"group": snap}) + "\n\n"
                last_ver = sig
            else:
                yield ": ping\n\n"
            await asyncio.sleep(1.5)

    return StreamingResponse(
        feed(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@app.post("/api/group/{group_id}/checkout")
def api_checkout_group(group_id: str):
    try:
        return import_group_to_cart(group_id).model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


# ─────────────────────── Tool invoke & SSE ───────────────────────


@app.post("/api/{name}/invoke")
async def invoke(name: str, args: dict[str, Any]):
    if name not in TOOL_HANDLERS:
        raise HTTPException(404, f"Unknown tool: {name}")
    try:
        return invoke_tool(name, args)
    except CommerceError:
        raise
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))


class ConversationCreateBody(BaseModel):
    title: str = Field("New conversation", max_length=120)


class ConversationPatchBody(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, pattern="^(ACTIVE|ARCHIVED)$")


@app.get("/api/conversations")
def api_list_conversations(include_archived: bool = False):
    return {"conversations": list_conversations(uid.get(), include_archived=include_archived)}


@app.post("/api/conversations")
def api_create_conversation(x: ConversationCreateBody | None = None):
    return create_conversation(uid.get(), (x.title if x else "New conversation"))


@app.get("/api/conversations/{conversation_id}")
def api_get_conversation(conversation_id: str):
    conv = get_conversation(uid.get(), conversation_id)
    if conv is None:
        raise HTTPException(404, "Conversation not found")
    return conv


@app.get("/api/conversations/{conversation_id}/messages")
def api_get_conversation_messages(conversation_id: str, limit: int = 50, offset: int = 0):
    try:
        return {"messages": get_messages(uid.get(), conversation_id, limit=min(200, max(1, limit)), offset=max(0, offset))}
    except ValueError:
        raise HTTPException(404, "Conversation not found")


@app.patch("/api/conversations/{conversation_id}")
def api_patch_conversation(conversation_id: str, x: ConversationPatchBody):
    conv = update_conversation(uid.get(), conversation_id, title=x.title, status=x.status)
    if conv is None:
        raise HTTPException(404, "Conversation not found")
    return conv


@app.delete("/api/conversations/{conversation_id}")
def api_delete_conversation(conversation_id: str):
    if not delete_conversation(uid.get(), conversation_id):
        raise HTTPException(404, "Conversation not found")
    return {"ok": True}


class TurnBody(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    confirmation_id: str | None = None
    conversation_id: str | None = None
    client_request_id: str | None = Field(default=None, max_length=128)


@app.post("/api/chat")
async def chat(x: TurnBody, request: Request):
    return StreamingResponse(
        stream(
            x.text,
            x.confirmation_id,
            request.headers["authorization"],
            conversation_id=x.conversation_id,
            client_request_id=x.client_request_id,
        ),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )


@app.get("/api/events")
async def events(request: Request):
    auth_header = request.headers.get("authorization", "")
    token_val = auth_header[7:] if auth_header[:7].lower() == "bearer " else ""
    current_user_id = uid.get()

    async def feed():
        last = None
        while not await request.is_disconnected():
            # Revalidate session on every tick so logout immediately terminates the stream
            if verify_session_token(token_val) != current_user_id:
                yield 'event: auth_error\ndata: {"error":"Session ended"}\n\n'
                break
            tok = uid.set(current_user_id)
            try:
                try:
                    o = current_order().model_dump()
                except ValueError:
                    o = None
                cart_data = view_cart().model_dump()
            finally:
                uid.reset(tok)
            data = json.dumps({"order": o, "cart": cart_data})
            if data != last:
                yield "data: " + data + "\n\n"
                last = data
            else:
                yield ": ping\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        feed(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


app.mount("/static", StaticFiles(directory="static"))
app.mount("/", remote)
