import asyncio
import csv
import io
import json
import re
import logging
import secrets
import threading
import time
from contextlib import asynccontextmanager
from html import escape as html_escape
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from fastapi import BackgroundTasks, Body, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse,
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from . import instagram as ig
from . import aimanager, cargo, catalog, channels, content, crm, health, mcp, reports, services, tgbot
from .config import settings
from .db import get_db, init_db
from .engine import contact_card as engine_contact_card
from .engine import sync_history as engine_sync_history
from .engine import refresh_avatars as engine_refresh_avatars
from .engine import broadcast_window
from .engine import (broadcast_audience, log_event, process_payload, record_message, refresh_expiring_tokens,
                     resubscribe_all, run_broadcast, run_due_jobs, run_due_reminders)
from .flows import (CHANNELS as FLOW_CHANNELS, IG_ONLY_TRIGGERS, TEMPLATE_CHANNEL, blank_graph, build_template,
                    generate_system, list_templates, normalize_generated, trigger_of, validate_graph)
from .models import (LANGS, SEND_KINDS, ApiToken, Broadcast, CargoParcel, Contact, EventLog, Flow, IGAccount, Message, NodeStat, Note,
                     AiUsage, ContentDraft, ContentMessage, PlanGrant, Product, TeamTg, User, utcnow)
from .plans import (PLANS, account_owner_active, TRIAL_DAYS, accounts_limit, chat_limit, content_limit, get_setting, is_active, plan_json, plans_public,
                    products_limit,
                    usage_json,
                    set_setting)
from .security import (decrypt, encrypt, hash_password, parse_signed_request, verify_password,
                       verify_webhook_signature)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("app")

WEB_DIR = Path(__file__).parent / "web"
UPLOAD_DIR = Path(settings.UPLOAD_DIR)


async def _background_loops():
    try:
        await asyncio.to_thread(resubscribe_all)
    except Exception:
        log.exception("resubscribe")
    tick = 0
    while True:
        try:
            await asyncio.to_thread(run_due_jobs)
            await asyncio.to_thread(run_due_reminders)
            if tick % 10 == 0:  # ~5 daqiqada bir
                await asyncio.to_thread(aimanager.run_followups)
            if tick % 20 == 0:  # ~10 daqiqada bir: kunlik email hisobot (vaqti kelganlarga)
                await asyncio.to_thread(reports.run_daily)
            if tick % 720 == 0:  # ~6 soatda bir
                await asyncio.to_thread(refresh_expiring_tokens)
            if tick % 240 == 120:  # ~2 soatda bir: Instagram ulanishi tirikmi
                await asyncio.to_thread(health.check_connections)
            await asyncio.to_thread(health.check_dead_tokens)
        except Exception:
            log.exception("background loop")
        tick += 1
        await asyncio.sleep(30)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    _promote_admins()
    _interrupt_broadcasts()
    _migrate_ai_managers()
    task = asyncio.create_task(_background_loops())
    yield
    task.cancel()


def _admin_emails() -> list[str]:
    return [e.strip().lower() for e in settings.ADMIN_EMAILS.split(",") if e.strip()]


_http = httpx.Client(timeout=15)


def _migrate_ai_managers():
    from .db import SessionLocal
    with SessionLocal() as db:
        if aimanager.migrate_ai_managers(db):
            log.info("AI menejer sozlamalari AI sotuvchiga ko'chirildi")


def _interrupt_broadcasts():
    """Server qayta ishga tushsa — tugallanmagan rassilkalar 'to'xtatildi' deb belgilanadi."""
    from .db import SessionLocal
    with SessionLocal() as db:
        for b in db.scalars(select(Broadcast).where(Broadcast.status == "running")):
            b.status = "interrupted"
            b.finished_at = utcnow()
        db.commit()


def _promote_admins():
    emails = _admin_emails()
    if not emails:
        return
    from .db import SessionLocal
    with SessionLocal() as db:
        for u in db.scalars(select(User).where(User.email.in_(emails))):
            u.is_admin = True
        db.commit()


app = FastAPI(title=settings.APP_NAME, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY, same_site="lax",
                   https_only=settings.APP_URL.startswith("https"), max_age=30 * 86400)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


@app.middleware("http")
async def csrf_guard(request: Request, call_next):
    # API'ga o'zgartiruvchi so'rovlar faqat bizning frontenddan (maxsus sarlavha bilan) keladi
    if request.url.path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if request.headers.get("x-chatflow") != "1":
            return JSONResponse({"error": "csrf"}, status_code=403)
    return await call_next(request)


# ---------------------------------------------------------------- yordamchilar

def err(code: str, status: int = 400):
    raise HTTPException(status_code=status, detail=code)


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    uid = request.session.get("uid")
    user = db.get(User, uid) if uid else None
    if not user:
        err("auth", 401)
    if user.is_blocked:
        request.session.clear()
        err("blocked", 403)
    return user


def owner_user(user: User = Depends(current_user)) -> User:
    """Faqat ish maydoni egasi (menejer emas)."""
    if user.is_manager:
        err("owner_only", 403)
    return user


def ws_id(user: User) -> int:
    return user.owner_id or user.id


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        err("forbidden", 403)
    return user


def owned_account(db: Session, user: User, account_id: int) -> IGAccount:
    acc = db.get(IGAccount, account_id)
    if not acc or acc.user_id != ws_id(user):
        err("not_found", 404)
    return acc


def owned_flow(db: Session, user: User, flow_id: int) -> Flow:
    flow = db.get(Flow, flow_id)
    if not flow or flow.account.user_id != ws_id(user):
        err("not_found", 404)
    return flow


def iso(dt) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def avatar_url(u: User) -> str:
    return f"/uploads/{u.avatar}" if u.avatar else ""


def user_json(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "lang": u.lang, "is_admin": u.is_admin,
            "plan": plan_json(u.workspace), "email_verified": u.email_verified,
            "role": "manager" if u.is_manager else "owner", "avatar_url": avatar_url(u),
            "google": bool(u.google_sub), "created_at": iso(u.created_at), "onboarding": onboarding_of(u),
            "daily_report": u.daily_report}


def onboarding_of(u: User) -> dict | None:
    """Sehrgar holati: None — ko'rsatilmaydi; aks holda {pending, biz, goals, about}."""
    if not u.onboarding_json or u.is_manager:
        return None
    try:
        data = json.loads(u.onboarding_json)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


ONB_BIZ = {"courses", "shop", "services", "other"}
ONB_GOALS = {"comments", "sales", "leads", "broadcasts"}


def account_json(a: IGAccount) -> dict:
    return {"id": a.id, "username": a.username, "name": a.name, "picture_url": a.picture_url,
            "followers": a.followers or 0, "active": a.active, "token_expires_at": iso(a.token_expires_at),
            "disconnected": a.token_invalid_at is not None, "cargo": cargo.enabled(a)}


def flow_summary(f: Flow) -> dict:
    trig = trigger_of(f.graph) or {}
    d = trig.get("data") or {}
    return {"id": f.id, "account_id": f.account_id, "name": f.name, "active": f.active, "runs": f.runs,
            "channel": f.channel or "ig",
            "trigger": {"kind": d.get("kind"), "keywords": d.get("keywords") or "", "match": d.get("match"),
                        "media_caption": d.get("media_caption") or ""},
            "nodes": len(f.graph["nodes"]), "updated_at": iso(f.updated_at), "created_at": iso(f.created_at)}


def contact_json(c: Contact) -> dict:
    return {"id": c.id, "igsid": c.igsid, "username": c.username, "name": c.name, "tags": c.tags,
            "fields": c.fields, "follows": c.follows, "last_seen_at": iso(c.last_seen_at),
            "created_at": iso(c.created_at), "stage": c.stage, "deal_value": c.deal_value or 0,
            "last_message_preview": c.last_message_preview, "last_message_at": iso(c.last_message_at),
            "assigned_to": c.assigned_to, "assignee": (c.assignee.name or c.assignee.email) if c.assignee else None,
            "manual": c.igsid.startswith("manual:"), "channel": c.channel, "unread": c.unread or 0,
            "avatar_url": f"/uploads/{c.avatar}" if c.avatar else ""}


def detect_lang(request: Request) -> str:
    q = request.query_params.get("lang")
    if q in LANGS:
        return q
    al = (request.headers.get("accept-language") or "").lower()
    for code, lang in (("tg", "tj"), ("tj", "tj"), ("uz", "uz"), ("ru", "ru")):
        if al.startswith(code) or f",{code}" in al:
            return lang
    return "en"


# ---------------------------------------------------------------- auth

@app.post("/api/auth/register")
def register(request: Request, background: BackgroundTasks, body: dict = Body(...), db: Session = Depends(get_db)):
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")
    name = str(body.get("name") or "").strip()[:120]
    lang = body.get("lang") if body.get("lang") in LANGS else "ru"
    if "@" not in email or len(email) > 255:
        err("email_invalid")
    if len(password) < 8:
        err("password_short")
    if db.scalar(select(User).where(User.email == email)):
        err("email_taken")
    user = User(email=email, name=name, password_hash=hash_password(password), lang=lang, plan="trial",
                plan_expires_at=utcnow() + timedelta(days=TRIAL_DAYS), last_login_at=utcnow(),
                onboarding_json='{"pending": true}')
    if email in _admin_emails():
        user.is_admin = True
    db.add(user)
    db.commit()
    request.session.clear()
    request.session["uid"] = user.id
    cfg = services.smtp_config(db)
    if cfg:
        _send_verify(background, cfg, user, db)
    return {"user": user_json(user)}


@app.post("/api/auth/login")
def login(request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == str(body.get("email") or "").strip().lower()))
    if not user or not verify_password(str(body.get("password") or ""), user.password_hash):
        err("login_failed", 401)
    if user.is_blocked or user.is_ai:
        err("blocked" if user.is_blocked else "login_failed", 403 if user.is_blocked else 401)
    user.last_login_at = utcnow()
    db.commit()
    request.session.clear()
    request.session["uid"] = user.id
    return {"user": user_json(user)}


@app.post("/api/auth/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


def verify_required(db: Session, user: User) -> bool:
    """Kirishdan oldin email kod bilan tasdiqlanishi kerakmi (SMTP bor, egasi, hali tasdiqlanmagan).
    Jamoa a'zolari istisno — ularning login/parolini ega yaratadi."""
    return bool(not user.email_verified and not user.is_manager and services.smtp_config(db))


@app.get("/api/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"user": user_json(user), "accounts": [account_json(a) for a in user.workspace.accounts],
            "ig_ready": settings.ig_ready, "telegram": get_setting(db, "telegram_username"),
            "verify_required": verify_required(db, user),
            "features": {"email": bool(services.smtp_config(db)), "ai": services.ai_available(db)}}


@app.get("/api/public/plans")
def plans_open(db: Session = Depends(get_db)):
    """Landing uchun tariflar (kirishsiz)."""
    return plans_public(db)


@app.get("/api/plans")
def plans(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {**plans_public(db), "current": plan_json(user.workspace), "usage": usage_json(db, user.workspace)}


@app.patch("/api/me")
def update_me(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    if "name" in body:
        user.name = str(body["name"] or "").strip()[:120]
    if body.get("lang") in LANGS:
        user.lang = body["lang"]
    if "avatar" in body:
        new = str(body["avatar"] or "").strip()
        # faqat shu foydalanuvchi yuklagan rasm
        if new and (not new.startswith(f"{user.id}-") or "/" in new or "\\" in new or not (UPLOAD_DIR / new).is_file()):
            err("bad_image")
        old = user.avatar
        user.avatar = new
        if old and old != new:
            (UPLOAD_DIR / old).unlink(missing_ok=True)
    if "daily_report" in body:
        user.daily_report = bool(body["daily_report"])
    if isinstance(body.get("onboarding"), dict) and onboarding_of(user) is not None:
        o, cur = body["onboarding"], onboarding_of(user) or {}
        if o.get("biz") in ONB_BIZ:
            cur["biz"] = o["biz"]
        if isinstance(o.get("goals"), list):
            cur["goals"] = [g for g in o["goals"] if g in ONB_GOALS]
        if "about" in o:
            cur["about"] = str(o["about"] or "")[:4000]
        if o.get("done"):
            cur["pending"] = False
        user.onboarding_json = json.dumps(cur, ensure_ascii=False)
    if body.get("new_password"):
        if not verify_password(str(body.get("password") or ""), user.password_hash):
            err("password_wrong")
        if len(str(body["new_password"])) < 8:
            err("password_short")
        user.password_hash = hash_password(str(body["new_password"]))
    db.commit()
    return {"user": user_json(user)}


# ---------------------------------------------------------------- Instagram akkauntlar

@app.get("/instagram/connect")
def instagram_connect(request: Request, db: Session = Depends(get_db)):
    if not request.session.get("uid"):
        return RedirectResponse("/login", status_code=303)
    if not settings.ig_ready:
        return RedirectResponse("/app/accounts?ig_error=not_configured", status_code=303)
    nxt = "welcome" if request.query_params.get("next") == "welcome" else ""
    state = _oauth_signer.dumps({"u": request.session["uid"], "n": nxt, "r": secrets.token_urlsafe(9)})
    return RedirectResponse(ig.authorize_url(state), status_code=302)


# Telefonda Instagram havolasi ko'pincha Instagram ilovasida yoki boshqa brauzerda ochiladi — u yerda
# ChatFlow sessiyasi yo'q. Shuning uchun foydalanuvchi state ichida (imzolangan, 30 daqiqa, bir martalik).
_oauth_signer = URLSafeTimedSerializer(settings.SECRET_KEY, salt="chatflow-ig-oauth")
_oauth_used: dict[str, float] = {}


def _oauth_state(state: str | None) -> dict | None:
    try:
        data = _oauth_signer.loads(state or "", max_age=1800)
    except (BadSignature, SignatureExpired):
        return None
    now = time.time()
    for k, at in list(_oauth_used.items()):
        if now - at > 1800:
            _oauth_used.pop(k, None)
    if not isinstance(data, dict) or data.get("r") in _oauth_used:
        return None
    _oauth_used[str(data.get("r"))] = now
    return data


def _oauth_page(ok: bool, text: str) -> HTMLResponse:
    """Sessiyasiz brauzer (Instagram ilovasi ichida) uchun natija sahifasi."""
    color, icon = ("#10b981", "✓") if ok else ("#e5161f", "!")
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ChatFlow</title></head><body style="margin:0;font-family:Inter,Arial,sans-serif;background:#f6f6f8;color:#111114;display:grid;place-items:center;min-height:100vh">
<div style="background:#fff;border-radius:24px;padding:32px 24px;max-width:360px;margin:16px;text-align:center;box-shadow:0 20px 50px -25px rgba(0,0,0,.3)">
<div style="width:64px;height:64px;border-radius:50%;background:{color};color:#fff;font-size:34px;font-weight:800;display:grid;place-items:center;margin:0 auto 16px">{icon}</div>
<div style="font-size:22px;font-weight:800;font-style:italic;margin-bottom:12px">Chat<span style="color:#e5161f">Flow</span></div>
<p style="font-size:16px;line-height:1.5;margin:0 0 20px">{html_escape(text)}</p>
<a href="{settings.APP_URL}/app/accounts" style="display:inline-block;background:#e5161f;color:#fff;text-decoration:none;font-weight:600;padding:12px 22px;border-radius:12px">ChatFlow</a>
</div></body></html>""", status_code=200 if ok else 400)


@app.get("/instagram/callback")
def instagram_callback(request: Request, code: str | None = None, state: str | None = None,
                       error: str | None = None, error_description: str | None = None,
                       db: Session = Depends(get_db)):
    uid = request.session.get("uid")
    data = _oauth_state(state)
    if not data and not uid:
        return RedirectResponse("/login", status_code=303)
    in_app = not uid  # boshqa brauzer / Instagram ilovasi: sessiya yo'q, natijani sahifada ko'rsatamiz
    base = "/welcome" if (data or {}).get("n") == "welcome" else "/app/accounts"

    def back(e: str):
        if in_app:
            return _oauth_page(False, f"Instagram: {e[:300]}")
        return RedirectResponse(f"{base}?ig_error={quote(e[:300])}", status_code=303)

    if error or not code:
        return back(error_description or error or "cancelled")
    if not data or (uid and data.get("u") != uid):
        return back("state")
    user = db.get(User, data.get("u"))
    if not user or user.is_blocked:
        return back("state")
    try:
        short = ig.exchange_code(code)
        token, expires_in = ig.get_long_lived_token(short["access_token"])
        me_ = ig.get_me(token)
        ig.subscribe_webhooks(token)
    except (ig.IGError, KeyError) as e:
        return back(str(e))

    ig_user_id = str(me_.get("user_id") or short.get("user_id"))
    acc = db.scalar(select(IGAccount).where(IGAccount.ig_user_id == ig_user_id))
    if user.is_manager:
        return back("owner_only")
    if acc and acc.user_id != user.id:
        return back("account_taken")
    if not acc and len(user.accounts) >= accounts_limit(user):
        return back("plan_limit")
    if not acc:
        acc = IGAccount(user_id=user.id, ig_user_id=ig_user_id, access_token_enc="")
        db.add(acc)
    acc.scoped_id = str(me_.get("id") or "")
    acc.username = me_.get("username") or ""
    acc.name = me_.get("name") or ""
    acc.picture_url = me_.get("profile_picture_url") or ""
    acc.followers = int(me_.get("followers_count") or 0)
    acc.access_token_enc = encrypt(token)
    acc.token_expires_at = utcnow() + timedelta(seconds=expires_in or 60 * 86400)
    acc.token_invalid_at = None
    acc.active = True
    onb = onboarding_of(user)
    if onb and onb.get("about") and not acc.ai_prompt:  # sehrgarda yozilgan biznes tavsifi AI sotuvchiga
        acc.ai_prompt = str(onb["about"])[:8000]
    db.commit()
    if in_app:
        return _oauth_page(True, f"@{acc.username} ✓ — Instagram ChatFlow'ga ulandi. Endi ChatFlow sahifasiga qayting.")
    return RedirectResponse(f"{base}?connected={quote(acc.username)}", status_code=303)


@app.get("/api/accounts/overview")
def accounts_overview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Akkauntlar sahifasi: har bir akkaunt holati va ko'rsatkichlari."""
    ws = user.workspace
    since = utcnow() - timedelta(days=7)
    items = []
    for a in ws.accounts:
        last_in = db.scalar(select(func.max(Message.created_at)).where(Message.account_id == a.id, Message.direction == "in"))
        last_ev = db.scalar(select(func.max(EventLog.created_at)).where(EventLog.account_id == a.id))
        last = max([x for x in (last_in, last_ev) if x], default=None)
        days = (a.token_expires_at - utcnow()).days if a.token_expires_at else None
        items.append({
            **account_json(a),
            "contacts": db.scalar(select(func.count(Contact.id)).where(Contact.account_id == a.id)) or 0,
            "flows_active": db.scalar(select(func.count(Flow.id)).where(Flow.account_id == a.id, Flow.active.is_(True))) or 0,
            "sent_7d": db.scalar(select(func.count(EventLog.id)).where(
                EventLog.account_id == a.id, EventLog.kind.in_(SEND_KINDS), EventLog.created_at >= since)) or 0,
            "inbound_7d": db.scalar(select(func.count(Message.id)).where(
                Message.account_id == a.id, Message.direction == "in", Message.created_at >= since)) or 0,
            "last_event_at": iso(last), "token_days": days,
            "ai": a.ai_enabled, "telegram": bool(a.tg_chat_id),
        })
    plan = plan_json(ws)
    return {"items": items, "limit": plan["accounts_limit"], "used": len(items), "ig_ready": settings.ig_ready}


@app.post("/api/accounts/{account_id}/toggle")
def account_toggle(account_id: int, user: User = Depends(owner_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    acc.active = not acc.active
    db.commit()
    return account_json(acc)


@app.delete("/api/accounts/{account_id}")
def account_delete(account_id: int, user: User = Depends(owner_user), db: Session = Depends(get_db)):
    db.delete(owned_account(db, user, account_id))
    db.commit()
    return {"ok": True}


@app.get("/api/accounts/{account_id}/media")
def account_media(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    try:
        items = ig.list_media(decrypt(acc.access_token_enc))
    except Exception:  # noqa: BLE001
        items = []
    return {"items": [{"id": m.get("id"), "caption": (m.get("caption") or "")[:200],
                       "thumbnail": m.get("thumbnail_url") or m.get("media_url"),
                       "type": m.get("media_type"), "timestamp": m.get("timestamp")} for m in items]}


# ---------------------------------------------------------------- statistika

@app.get("/api/stats")
def stats(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    now = utcnow()
    sent = lambda since: db.scalar(select(func.count(EventLog.id)).where(  # noqa: E731
        EventLog.account_id == acc.id, EventLog.kind.in_(SEND_KINDS), EventLog.created_at >= since)) or 0
    return {
        "sent_24h": sent(now - timedelta(hours=24)),
        "sent_7d": sent(now - timedelta(days=7)),
        "contacts": db.scalar(select(func.count(Contact.id)).where(Contact.account_id == acc.id)) or 0,
        "contacts_7d": db.scalar(select(func.count(Contact.id)).where(
            Contact.account_id == acc.id, Contact.created_at >= now - timedelta(days=7))) or 0,
        "flows_active": db.scalar(select(func.count(Flow.id)).where(
            Flow.account_id == acc.id, Flow.active.is_(True))) or 0,
        "flows_total": db.scalar(select(func.count(Flow.id)).where(Flow.account_id == acc.id)) or 0,
        "runs_total": db.scalar(select(func.sum(Flow.runs)).where(Flow.account_id == acc.id)) or 0,
    }


@app.get("/api/home")
def home_overview(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Bosh sahifa: bugungi ko'rsatkichlar (o'tgan davr bilan), diqqat talab qiladiganlar, so'nggi suhbatlar."""
    acc = owned_account(db, user, account_id)
    now = utcnow()

    def msgs(direction: str, a, b) -> int:
        return db.scalar(select(func.count(Message.id)).where(
            Message.account_id == acc.id, Message.direction == direction, Message.created_at >= a, Message.created_at < b)) or 0

    def contacts(a, b) -> int:
        return db.scalar(select(func.count(Contact.id)).where(
            Contact.account_id == acc.id, Contact.created_at >= a, Contact.created_at < b)) or 0

    def leads(a, b) -> int:
        return db.scalar(select(func.count(func.distinct(EventLog.contact_id))).where(
            EventLog.account_id == acc.id, EventLog.kind == "answer", EventLog.detail.like("%phone%"),
            EventLog.created_at >= a, EventLog.created_at < b)) or 0

    d1, d2, w1, w2 = now - timedelta(days=1), now - timedelta(days=2), now - timedelta(days=7), now - timedelta(days=14)
    types = {s_["id"]: s_["type"] for s_ in crm.get_stages(acc)}
    unassigned = sum(1 for (st,) in db.execute(select(Contact.stage).where(
        Contact.account_id == acc.id, Contact.assigned_to.is_(None), Contact.stage.is_not(None))).all()
        if types.get(st) == "open")
    sources = dict(db.execute(select(Message.source, func.count(Message.id)).where(
        Message.account_id == acc.id, Message.direction == "out", Message.created_at >= w1)
        .group_by(Message.source)).all())
    recent = db.scalars(select(Contact).where(Contact.account_id == acc.id, Contact.last_message_at.is_not(None))
                        .order_by(Contact.last_message_at.desc()).limit(6)).all()
    return {
        "kpi": {
            "in_24h": [msgs("in", d1, now), msgs("in", d2, d1)],
            "out_24h": [msgs("out", d1, now), msgs("out", d2, d1)],
            "contacts_7d": [contacts(w1, now), contacts(w2, w1)],
            "leads_7d": [leads(w1, now), leads(w2, w1)],
        },
        "attention": {
            "unread": db.scalar(select(func.count(Contact.id)).where(Contact.account_id == acc.id, Contact.unread > 0)) or 0,
            "closing": db.scalar(select(func.count(Contact.id)).where(
                Contact.account_id == acc.id, Contact.last_inbound_at > now - timedelta(hours=24),
                Contact.last_inbound_at < now - timedelta(hours=21), Contact.unread > 0)) or 0,
            "overdue": db.scalar(select(func.count(Note.id)).where(
                Note.account_id == acc.id, Note.remind_at.is_not(None), Note.remind_at < now, Note.done.is_(False))) or 0,
            "unassigned": unassigned,
            "human": db.scalar(select(func.count(Contact.id)).where(
                Contact.account_id == acc.id, Contact.bot_paused_until > now)) or 0,
        },
        "sources_7d": {k: sources.get(k, 0) for k in ("flow", "ai", "agent", "app", "broadcast")},
        "recent": [_conv_json(c) for c in recent],
        "ai": acc.ai_enabled, "ai_name": acc.ai_name or "",
    }


# ---------------------------------------------------------------- ssenariylar

@app.get("/api/templates")
def templates_list(user: User = Depends(current_user)):
    return {"items": list_templates(user.lang)}


@app.get("/api/flows")
def flows_list(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    ids = [f.id for f in acc.flows]
    users, conv, last = {}, {}, {}
    if ids:
        users = dict(db.execute(select(EventLog.flow_id, func.count(func.distinct(EventLog.contact_id))).where(
            EventLog.flow_id.in_(ids)).group_by(EventLog.flow_id)).all())
        conv = dict(db.execute(select(EventLog.flow_id, func.count(func.distinct(EventLog.contact_id))).where(
            EventLog.flow_id.in_(ids), EventLog.kind.in_(CONVERT_KINDS)).group_by(EventLog.flow_id)).all())
        last = dict(db.execute(select(EventLog.flow_id, func.max(EventLog.created_at)).where(
            EventLog.flow_id.in_(ids)).group_by(EventLog.flow_id)).all())
    items = []
    for f in sorted(acc.flows, key=lambda f: f.id, reverse=True):
        u = users.get(f.id, 0)
        items.append({**flow_summary(f), "users": u, "converted": conv.get(f.id, 0),
                      "conversion": round(conv.get(f.id, 0) * 100 / u) if u else 0, "last_run": iso(last.get(f.id))})
    return {"items": items}


# Konversiya: mijoz ssenariyda harakat qildi (tugma bosdi yoki savolga javob berdi)
CONVERT_KINDS = ("click", "answer")


@app.get("/api/flows/{flow_id}/analytics")
def flow_analytics(flow_id: int, days: int = 30, user: User = Depends(current_user), db: Session = Depends(get_db)):
    flow = owned_flow(db, user, flow_id)
    days = days if days in (7, 30, 90) else 30
    since = utcnow() - timedelta(days=days)
    rows = db.execute(select(EventLog.contact_id, EventLog.kind, EventLog.created_at).where(
        EventLog.flow_id == flow.id, EventLog.created_at >= since, EventLog.contact_id.is_not(None))).all()
    started, converted = set(), set()
    day_started: dict[str, set] = {}
    day_conv: dict[str, set] = {}
    for cid, kind, at in rows:
        day = at.date().isoformat()
        started.add(cid)
        day_started.setdefault(day, set()).add(cid)
        if kind in CONVERT_KINDS:
            converted.add(cid)
            day_conv.setdefault(day, set()).add(cid)
    return {"flow": flow_summary(flow), "days": days, "started": len(started), "converted": len(converted),
            "conversion": round(len(converted) * 100 / len(started)) if started else 0,
            "series": {"started": [{"date": d, "value": len(day_started.get(d, ()))} for d in _days(days)],
                       "converted": [{"date": d, "value": len(day_conv.get(d, ()))} for d in _days(days)]}}


def _sync_trigger(flow: Flow) -> None:
    trig = trigger_of(flow.graph) or {}
    flow.trigger_kind = (trig.get("data") or {}).get("kind") or ""


@app.post("/api/flows")
def flow_create(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    channel = str(body.get("channel") or "ig")
    if channel not in FLOW_CHANNELS:
        err("bad_channel")
    template = body.get("template")
    if template:
        try:
            name, graph = build_template(str(template), user.lang)
        except KeyError:
            err("template_not_found")
        tch = TEMPLATE_CHANNEL.get(str(template), "ig")
        if tch != "all" and channel != tch:
            channel = tch  # shablon boshqa kanal uchun — shablon kanali ustun
    else:
        name, graph = "", blank_graph(channel)
    flow = Flow(account_id=acc.id, name=(str(body.get("name") or "").strip() or name or "Flow")[:120], channel=channel)
    flow.graph = graph
    _sync_trigger(flow)
    db.add(flow)
    db.commit()
    return flow_summary(flow)


@app.get("/api/flows/{flow_id}")
def flow_get(flow_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    flow = owned_flow(db, user, flow_id)
    return {**flow_summary(flow), "graph": flow.graph, "errors": validate_graph(flow.graph, flow.channel or "ig")}


@app.put("/api/flows/{flow_id}")
def flow_save(flow_id: int, body: dict = Body(...), user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    flow = owned_flow(db, user, flow_id)
    if "name" in body:
        flow.name = str(body["name"] or "").strip()[:120] or flow.name
    if "graph" in body:
        graph = body["graph"] or {}
        if len(json.dumps(graph)) > 500_000:
            err("graph_too_large")
        # Faqat kerakli maydonlarni saqlaymiz
        flow.graph = {
            "nodes": [{"id": str(n.get("id")), "type": n.get("type"), "data": n.get("data") or {},
                       "position": {"x": float((n.get("position") or {}).get("x") or 0),
                                    "y": float((n.get("position") or {}).get("y") or 0)}}
                      for n in graph.get("nodes") or []],
            "edges": [{"id": str(e.get("id")), "source": e.get("source"), "target": e.get("target"),
                       "sourceHandle": e.get("sourceHandle") or "out"} for e in graph.get("edges") or []],
        }
        _sync_trigger(flow)
    if "channel" in body:
        if body["channel"] not in FLOW_CHANNELS:
            err("bad_channel")
        flow.channel = body["channel"]
    errors = validate_graph(flow.graph, flow.channel or "ig")
    if "active" in body:
        flow.active = bool(body["active"])
    if errors and flow.active:
        flow.active = False
    flow.updated_at = utcnow()
    db.commit()
    return {**flow_summary(flow), "errors": errors}


@app.post("/api/flows/{flow_id}/duplicate")
def flow_duplicate(flow_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    src = owned_flow(db, user, flow_id)
    copy = Flow(account_id=src.account_id, name=f"{src.name} (2)"[:120], graph_json=src.graph_json,
                trigger_kind=src.trigger_kind, active=False, channel=src.channel or "ig")
    db.add(copy)
    db.commit()
    return flow_summary(copy)


@app.delete("/api/flows/{flow_id}")
def flow_delete(flow_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(owned_flow(db, user, flow_id))
    db.commit()
    return {"ok": True}


@app.post("/api/flows/{flow_id}/webhook-test")
def flow_webhook_test(flow_id: int, body: dict = Body(...), user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    """Blokdagi URL'ga namunaviy JSON yuboradi (oxirgi kontakt ma'lumoti bilan)."""
    from .engine import webhook_payload
    flow = owned_flow(db, user, flow_id)
    url = str(body.get("url") or "").strip()
    if not url.startswith(("https://", "http://")):
        raise HTTPException(400, "bad_url")
    contact = db.scalars(select(Contact).where(Contact.account_id == flow.account_id)
                         .order_by(Contact.id.desc()).limit(1)).first()
    payload = webhook_payload(flow.account, flow, contact, {"extra": body.get("extra") or []}, test=True)
    return {**services.send_webhook(url, payload), "payload": payload}


@app.get("/api/flows/{flow_id}/stats")
def flow_stats(flow_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    flow = owned_flow(db, user, flow_id)
    out: dict[str, dict[str, int]] = {}
    for s in db.scalars(select(NodeStat).where(NodeStat.flow_id == flow.id)):
        out.setdefault(s.node_id, {})[s.key] = s.count
    return {"runs": flow.runs, "nodes": out}


# ---------------------------------------------------------------- kontaktlar

def _contacts_query(db: Session, acc: IGAccount, q: str, tag: str, flow_id: int = 0):
    stmt = select(Contact).where(Contact.account_id == acc.id)
    if flow_id:
        stmt = stmt.where(Contact.id.in_(select(EventLog.contact_id).where(EventLog.flow_id == flow_id)))
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(Contact.username).like(like), func.lower(Contact.name).like(like),
                              func.lower(Contact.fields_json).like(like)))
    if tag:
        stmt = stmt.where(Contact.tags_json.like(f'%{json.dumps(tag, ensure_ascii=False)}%'))
    return stmt


@app.get("/api/contacts")
def contacts_list(account_id: int, q: str = "", tag: str = "", page: int = 1, flow: int = 0,
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    stmt = _contacts_query(db, acc, q.strip(), tag.strip(), flow)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    per = 50
    rows = db.scalars(stmt.order_by(Contact.last_seen_at.desc()).offset((max(page, 1) - 1) * per).limit(per)).all()
    all_tags: set[str] = set()
    for (tags_json,) in db.execute(select(Contact.tags_json).where(Contact.account_id == acc.id)):
        try:
            all_tags.update(json.loads(tags_json or "[]"))
        except ValueError:
            pass
    return {"items": [contact_json(c) for c in rows], "total": total, "per_page": per,
            "tags": sorted(all_tags)}


@app.patch("/api/contacts/{contact_id}")
def contact_update(contact_id: int, body: dict = Body(...), user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    c = db.get(Contact, contact_id)
    if not c or c.account.user_id != ws_id(user):
        err("not_found", 404)
    if isinstance(body.get("tags"), list):
        c.tags = body["tags"]
    if isinstance(body.get("fields"), dict):
        c.fields = {str(k)[:30]: str(v)[:500] for k, v in body["fields"].items()}
    if "name" in body:
        c.name = str(body["name"] or "")[:255]
    if "deal_value" in body:
        try:
            c.deal_value = max(0, min(int(body["deal_value"] or 0), 10**12))
        except (TypeError, ValueError):
            err("bad_number")
    db.commit()
    if "stage" in body:
        stage = body["stage"] or None
        if stage is not None and not crm.stage_by_id(c.account, stage):
            err("bad_stage")
        crm.set_stage(db, c, stage, user.name or user.email)
    if "assigned_to" in body:
        target = body["assigned_to"]
        member = db.get(User, int(target)) if target else None
        if target and (not member or ws_id(member) != ws_id(user)):
            err("bad_member")
        if (member.id if member else None) != c.assigned_to:
            crm.assign(db, c, member, user.name or user.email)
            if member and member.id != user.id:
                tgbot.notify(db, c.account, engine_contact_card(c, "👤 " + (c.username and f"@{c.username}" or c.name or "")), c, member.id)
    return contact_json(c)


@app.get("/api/contacts/export.csv")
def contacts_export(account_id: int, q: str = "", tag: str = "", user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    rows = db.scalars(_contacts_query(db, acc, q.strip(), tag.strip()).order_by(Contact.id)).all()
    keys = sorted({k for c in rows for k in c.fields})
    buf = io.StringIO()
    buf.write("﻿")  # Excel UTF-8 ni to'g'ri ochishi uchun
    w = csv.writer(buf)
    stages = {s["id"]: s["name"] for s in crm.get_stages(acc)}
    w.writerow(["username", "name", "stage", "deal_value", "tags", "follows", "first_seen", "last_seen", *keys])
    for c in rows:
        w.writerow([c.username, c.name, stages.get(c.stage or "", ""), c.deal_value or 0, ", ".join(c.tags),
                    "" if c.follows is None else int(c.follows), iso(c.created_at), iso(c.last_seen_at),
                    *[c.fields.get(k, "") for k in keys]])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="contacts-{acc.username}.csv"'})


# ---------------------------------------------------------------- faollik

ACTIVITY_GROUPS = {
    "replies": ("comment_reply", "private_reply", "dm_reply", "agent_reply", "broadcast"),
    "actions": ("click", "answer"),
    "ai": ("ai_reply",),
    "issues": ("error", "skipped"),
}


@app.get("/api/activity")
def activity(account_id: int, group: str = "", flow: int = 0, q: str = "", before: int = 0,
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    stmt = select(EventLog).where(EventLog.account_id == acc.id)
    if group in ACTIVITY_GROUPS:
        stmt = stmt.where(EventLog.kind.in_(ACTIVITY_GROUPS[group]))
    if flow:
        stmt = stmt.where(EventLog.flow_id == flow)
    if q.strip():
        like = f"%{q.strip().lower().lstrip('@')}%"
        stmt = stmt.where(or_(func.lower(EventLog.username).like(like), func.lower(EventLog.incoming).like(like),
                              func.lower(EventLog.detail).like(like)))
    if before:
        stmt = stmt.where(EventLog.id < before)
    rows = db.scalars(stmt.order_by(EventLog.id.desc()).limit(51)).all()
    more, rows = len(rows) > 50, rows[:50]
    names = {f.id: f.name for f in acc.flows}
    out = {"items": [{"id": r.id, "kind": r.kind, "username": r.username, "incoming": r.incoming,
                      "detail": r.detail, "flow_id": r.flow_id, "flow_name": names.get(r.flow_id or 0, ""),
                      "contact_id": r.contact_id, "created_at": iso(r.created_at)} for r in rows],
           "more": more, "flows": [{"id": i, "name": n} for i, n in names.items()]}
    if not before:
        now = utcnow()
        since = now - timedelta(hours=24)
        recent = db.execute(select(EventLog.kind, EventLog.contact_id, EventLog.created_at).where(
            EventLog.account_id == acc.id, EventLog.created_at >= since)).all()
        hours = [0] * 24
        for kind, _, at in recent:
            if kind in SEND_KINDS:
                idx = 23 - int((now - at).total_seconds() // 3600)
                if 0 <= idx < 24:
                    hours[idx] += 1
        out["stats"] = {
            "sent": sum(1 for k, _, _ in recent if k in SEND_KINDS),
            "contacts": len({c for _, c, _ in recent if c}),
            "actions": sum(1 for k, _, _ in recent if k in ("click", "answer")),
            "ai": sum(1 for k, _, _ in recent if k == "ai_reply"),
            "errors": sum(1 for k, _, _ in recent if k == "error"),
            "hours": hours,
        }
    return out


# ---------------------------------------------------------------- Meta webhook

@app.get("/webhook")
def webhook_verify(request: Request):
    p = request.query_params
    if (p.get("hub.mode") == "subscribe" and settings.WEBHOOK_VERIFY_TOKEN
            and p.get("hub.verify_token") == settings.WEBHOOK_VERIFY_TOKEN):
        return PlainTextResponse(p.get("hub.challenge", ""))
    return PlainTextResponse("Forbidden", status_code=403)


def _webhook_summary(payload: dict) -> str:
    parts = []
    for entry in payload.get("entry", []) if isinstance(payload, dict) else []:
        kinds = [c.get("field", "?") for c in entry.get("changes", [])]
        for ev in entry.get("messaging", []):
            if "postback" in ev:
                kinds.append("postback")
            elif (ev.get("message") or {}).get("is_echo"):
                kinds.append("echo")
            elif "message" in ev:
                kinds.append("message")
            else:
                kinds.append("+".join(k for k in ev if k not in ("sender", "recipient", "timestamp")) or "?")
        parts.append(f"{entry.get('id')}: {', '.join(kinds) or '-'}")
    return f"object={payload.get('object')} " + "; ".join(parts)


@app.post("/webhook")
async def webhook_receive(request: Request, background: BackgroundTasks):
    body = await request.body()
    if not verify_webhook_signature(body, request.headers.get("x-hub-signature-256")):
        log.warning("webhook: imzo noto'g'ri")
        return PlainTextResponse("Invalid signature", status_code=403)
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return PlainTextResponse("Bad JSON", status_code=400)
    log.info("webhook: %s", _webhook_summary(payload))
    background.add_task(process_payload, payload)
    return PlainTextResponse("EVENT_RECEIVED")


# ---------------------------------------------------------------- Telegram bot webhook (egasining boti)

@app.post("/tg/{account_id}")
async def telegram_webhook(account_id: int, request: Request, background: BackgroundTasks):
    from .db import SessionLocal
    secret = request.headers.get("x-telegram-bot-api-secret-token") or ""
    try:
        update = await request.json()
    except ValueError:
        return PlainTextResponse("ok")

    def handle():
        with SessionLocal() as db:
            acc = db.get(IGAccount, account_id)
            if not acc or not acc.tg_secret or not secrets.compare_digest(secret, acc.tg_secret):
                return
            try:
                tgbot.handle_update(db, acc, update)
            except Exception:  # noqa: BLE001
                log.exception("telegram update")

    background.add_task(handle)
    return PlainTextResponse("ok")


@app.post("/tgc/{account_id}")
async def telegram_channel_webhook(account_id: int, request: Request, background: BackgroundTasks):
    """Telegram kanali: mijozlar biznes botiga (yoki Telegram Business orqali egasining lichkasiga) yozadi."""
    from .db import SessionLocal
    secret = request.headers.get("x-telegram-bot-api-secret-token") or ""
    try:
        update = await request.json()
    except ValueError:
        return PlainTextResponse("ok")

    def handle():
        with SessionLocal() as db:
            acc = db.get(IGAccount, account_id)
            if not acc or not acc.tgc_secret or not secrets.compare_digest(secret, acc.tgc_secret):
                return
            if not account_owner_active(acc):
                return
            try:
                channels.handle_update(db, acc, update)
            except Exception:  # noqa: BLE001
                db.rollback()
                log.exception("telegram channel update")

    background.add_task(handle)
    return PlainTextResponse("ok")


# ---------------------------------------------------------------- Meta talab qiladigan sahifalar

def _legal(request: Request, page: str, code: str = ""):
    return templates.TemplateResponse(request, "legal.html", {"page": page, "lang": detect_lang(request),
                                                              "settings": settings, "code": code})


@app.get("/privacy")
def privacy(request: Request):
    return _legal(request, "privacy")


@app.get("/terms")
def terms(request: Request):
    return _legal(request, "terms")


@app.get("/data-deletion")
def data_deletion_page(request: Request, code: str = ""):
    return _legal(request, "deletion", code)


def _delete_by_signed_request(signed_request: str, db: Session) -> bool:
    data = parse_signed_request(signed_request)
    if not data or not data.get("user_id"):
        return False
    uid = str(data["user_id"])
    for acc in db.scalars(select(IGAccount).where((IGAccount.scoped_id == uid) | (IGAccount.ig_user_id == uid))):
        db.delete(acc)
    db.commit()
    return True


@app.post("/data-deletion")
def data_deletion_callback(signed_request: str = Form(...), db: Session = Depends(get_db)):
    if not _delete_by_signed_request(signed_request, db):
        return JSONResponse({"error": "invalid signed_request"}, status_code=400)
    code = secrets.token_hex(8)
    return {"url": f"{settings.APP_URL}/data-deletion?code={code}", "confirmation_code": code}


@app.post("/deauthorize")
def deauthorize_callback(signed_request: str = Form(...), db: Session = Depends(get_db)):
    _delete_by_signed_request(signed_request, db)
    return PlainTextResponse("ok")


# ---------------------------------------------------------------- grafiklar uchun qatorlar

def _days(n: int) -> list[str]:
    today = utcnow().date()
    return [(today - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


def _series(dates, n: int) -> list[dict]:
    counts = Counter(d.date().isoformat() for d in dates if d)
    return [{"date": day, "value": counts.get(day, 0)} for day in _days(n)]


@app.get("/api/stats/series")
def stats_series(account_id: int, days: int = 30, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    days = max(7, min(days, 90))
    since = utcnow() - timedelta(days=days)
    logs = db.execute(select(EventLog.created_at, EventLog.kind, EventLog.flow_id).where(
        EventLog.account_id == acc.id, EventLog.created_at >= since)).all()
    sends = [r.created_at for r in logs if r.kind in SEND_KINDS]
    clicks = [r.created_at for r in logs if r.kind == "click"]
    contacts = db.scalars(select(Contact.created_at).where(Contact.account_id == acc.id,
                                                           Contact.created_at >= since)).all()
    names = {f.id: f.name for f in acc.flows}
    top = Counter(r.flow_id for r in logs if r.kind in SEND_KINDS and r.flow_id in names).most_common(5)
    return {"sent": _series(sends, days), "contacts": _series(contacts, days), "clicks": _series(clicks, days),
            "top_flows": [{"id": fid, "name": names[fid], "value": n} for fid, n in top]}


# ---------------------------------------------------------------- admin panel

def _user_status(u: User) -> str:
    if u.is_blocked:
        return "blocked"
    if not is_active(u):
        return "expired"
    return u.plan if u.plan in ("pro", "creator", "business") else "trial"


def _sent_by_account(db: Session, days: int = 30) -> dict[int, int]:
    rows = db.execute(select(EventLog.account_id, func.count(EventLog.id)).where(
        EventLog.kind.in_(SEND_KINDS), EventLog.created_at >= utcnow() - timedelta(days=days))
        .group_by(EventLog.account_id)).all()
    return {aid: n for aid, n in rows if aid}


def admin_user_row(u: User, sent_30d: dict[int, int]) -> dict:
    return {**user_json(u), "is_blocked": u.is_blocked, "status": _user_status(u),
            "created_at": iso(u.created_at), "last_login_at": iso(u.last_login_at),
            "accounts": [a.username for a in u.accounts],
            "flows": sum(len(a.flows) for a in u.accounts),
            "sent_30d": sum(sent_30d.get(a.id, 0) for a in u.accounts)}


@app.get("/api/admin/overview")
def admin_overview(admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    now = utcnow()
    users = db.scalars(select(User)).all()
    customers = [u for u in users if not u.is_admin]  # admin hisoblari statistikaga kirmaydi
    status = Counter(_user_status(u) for u in customers)
    mrr = sum(PLANS[u.plan]["price"] for u in customers if _user_status(u) in ("pro", "creator", "business"))
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    revenue_by_day: Counter = Counter()
    for g in db.scalars(select(PlanGrant).where(PlanGrant.created_at >= now - timedelta(days=30))):
        revenue_by_day[g.created_at.date().isoformat()] += g.amount
    sends = db.scalars(select(EventLog.created_at).where(
        EventLog.kind.in_(SEND_KINDS), EventLog.created_at >= now - timedelta(days=30))).all()
    return {
        "users_total": len(users),
        "users_7d": sum(1 for u in users if u.created_at and u.created_at >= now - timedelta(days=7)),
        "status": dict(status),
        "mrr": mrr,
        "revenue_month": db.scalar(select(func.sum(PlanGrant.amount)).where(PlanGrant.created_at >= month_start)) or 0,
        "revenue_total": db.scalar(select(func.sum(PlanGrant.amount))) or 0,
        "ig_accounts": db.scalar(select(func.count(IGAccount.id))) or 0,
        "flows_active": db.scalar(select(func.count(Flow.id)).where(Flow.active.is_(True))) or 0,
        "contacts": db.scalar(select(func.count(Contact.id))) or 0,
        "sent_24h": sum(1 for d in sends if d >= now - timedelta(hours=24)),
        "series": {
            "signups": _series([u.created_at for u in users if u.created_at and u.created_at >= now - timedelta(days=30)], 30),
            "sent": _series(sends, 30),
            "revenue": [{"date": day, "value": revenue_by_day.get(day, 0)} for day in _days(30)],
        },
        "currency": "TJS",
    }


@app.get("/api/admin/users")
def admin_users(q: str = "", status: str = "", page: int = 1, admin: User = Depends(admin_user),
                db: Session = Depends(get_db)):
    stmt = select(User).order_by(User.id.desc())
    if q.strip():
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(User.email).like(like), func.lower(User.name).like(like)))
    users = db.scalars(stmt).all()
    if status:
        users = [u for u in users if _user_status(u) == status]
    per = 50
    sent = _sent_by_account(db)
    chunk = users[(max(page, 1) - 1) * per: max(page, 1) * per]
    return {"items": [admin_user_row(u, sent) for u in chunk], "total": len(users), "per_page": per}


def _admin_detail(db: Session, u: User) -> dict:
    grants = db.scalars(select(PlanGrant).where(PlanGrant.user_id == u.id).order_by(PlanGrant.id.desc())).all()
    return {**admin_user_row(u, _sent_by_account(db)),
            "grants": [{"id": g.id, "plan": g.plan, "days": g.days, "amount": g.amount, "note": g.note,
                        "created_at": iso(g.created_at), "expires_at": iso(g.expires_at)} for g in grants]}


def _get_user(db: Session, user_id: int) -> User:
    u = db.get(User, user_id)
    if not u:
        err("not_found", 404)
    return u


@app.get("/api/admin/users/{user_id}")
def admin_user_detail(user_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    return _admin_detail(db, _get_user(db, user_id))


@app.post("/api/admin/users/{user_id}/grant")
def admin_grant(user_id: int, body: dict = Body(...), admin: User = Depends(admin_user),
                db: Session = Depends(get_db)):
    u = _get_user(db, user_id)
    plan = body.get("plan")
    if plan not in PLANS:
        err("bad_plan")
    try:
        days = int(body.get("days") or 30)
        amount = int(body.get("amount") or 0)
    except (TypeError, ValueError):
        err("bad_number")
    if not 1 <= days <= 3650 or amount < 0:
        err("bad_number")
    now = utcnow()
    current = u.plan_expires_at or now
    # O'sha tarif hali amal qilsa — muddat uzaytiriladi, aks holda bugundan boshlanadi
    base = current if (u.plan == plan and current > now) else now
    u.plan = plan
    u.plan_expires_at = base + timedelta(days=days)
    db.add(PlanGrant(user_id=u.id, plan=plan, days=days, amount=amount, note=str(body.get("note") or "")[:255],
                     granted_by=admin.id, expires_at=u.plan_expires_at))
    db.commit()
    return _admin_detail(db, u)


@app.post("/api/admin/users/{user_id}/expire")
def admin_expire(user_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    u = _get_user(db, user_id)
    u.plan_expires_at = utcnow()
    db.commit()
    return _admin_detail(db, u)


@app.post("/api/admin/users/{user_id}/delete")
def admin_delete_user(user_id: int, body: dict = Body(...), admin: User = Depends(admin_user),
                      db: Session = Depends(get_db)):
    """Foydalanuvchini butunlay o'chirish: Instagram akkauntlari, ssenariylar, chatlar, CRM, jamoasi.
    Xavfsizlik: o'zini va boshqa adminlarni o'chirib bo'lmaydi; email qo'lda yozib tasdiqlanadi."""
    u = _get_user(db, user_id)
    if u.id == admin.id:
        err("self")
    if u.is_admin:
        err("admin_protected")
    if str(body.get("confirm") or "").strip().lower() != u.email.lower():
        err("confirm_mismatch")
    members = list(db.scalars(select(User).where(User.owner_id == u.id)))
    people = [u, *members]
    ids = [p.id for p in people]
    # boshqa ish joylaridagi mijozlar bu odamlarga biriktirilgan bo'lsa — bo'shatamiz
    for c in db.scalars(select(Contact).where(Contact.assigned_to.in_(ids))):
        c.assigned_to = None
    # yuklangan rasmlar (profil va mijoz avatarlari)
    files = [p.avatar for p in people if p.avatar]
    acc_ids = [a.id for a in u.accounts]
    if acc_ids:
        files += [a for (a,) in db.execute(select(Contact.avatar).where(Contact.account_id.in_(acc_ids), Contact.avatar != ""))]
    db.execute(PlanGrant.__table__.delete().where(PlanGrant.user_id.in_(ids)))
    db.execute(TeamTg.__table__.delete().where(TeamTg.user_id.in_(ids)))
    db.execute(ApiToken.__table__.delete().where(ApiToken.user_id.in_(ids)))
    for m in members:
        db.delete(m)
    db.delete(u)  # Instagram akkauntlari va ularning ma'lumotlari kaskad bilan
    db.commit()
    for f in files:
        if f and "/" not in f and "\\" not in f:
            (UPLOAD_DIR / f).unlink(missing_ok=True)
    log.info("admin %s foydalanuvchini o'chirdi: id=%s, akkauntlar=%s, jamoa=%s", admin.id, user_id, len(acc_ids), len(members))
    return {"ok": True, "accounts": len(acc_ids), "members": len(members)}


@app.post("/api/admin/users/{user_id}/block")
def admin_block(user_id: int, body: dict = Body(...), admin: User = Depends(admin_user),
                db: Session = Depends(get_db)):
    u = _get_user(db, user_id)
    if u.id == admin.id:
        err("self")
    u.is_blocked = bool(body.get("blocked"))
    db.commit()
    return _admin_detail(db, u)


@app.get("/api/admin/settings")
def admin_settings(admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    return {"telegram_username": get_setting(db, "telegram_username")}


@app.put("/api/admin/settings")
def admin_settings_save(body: dict = Body(...), admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    tg = str(body.get("telegram_username") or "").strip()
    for prefix in ("https://t.me/", "http://t.me/", "t.me/", "@"):
        if tg.startswith(prefix):
            tg = tg[len(prefix):]
    tg = tg.strip("/")
    if tg and not all(c.isalnum() or c == "_" for c in tg):
        err("bad_telegram")
    set_setting(db, "telegram_username", tg[:64])
    return {"telegram_username": tg[:64]}


# ---------------------------------------------------------------- email: tasdiqlash va parolni tiklash

_signer = URLSafeTimedSerializer(settings.SECRET_KEY, salt="chatflow-auth")

EMAIL_TEXT = {
    "en": {"reset_s": "Reset your ChatFlow password", "reset_t": "Reset password",
           "reset_b": "Someone (hopefully you) asked to reset the password of your ChatFlow account. The link is valid for 1 hour.",
           "reset_btn": "Set a new password",
           "verify_s": "Confirm your email — ChatFlow", "verify_t": "Confirm your email",
           "verify_b": "Welcome to ChatFlow! Please confirm your email address.", "verify_btn": "Confirm email"},
    "ru": {"reset_s": "Восстановление пароля ChatFlow", "reset_t": "Восстановление пароля",
           "reset_b": "Кто-то (надеемся, вы) запросил сброс пароля аккаунта ChatFlow. Ссылка действует 1 час.",
           "reset_btn": "Задать новый пароль",
           "verify_s": "Подтвердите email — ChatFlow", "verify_t": "Подтвердите email",
           "verify_b": "Добро пожаловать в ChatFlow! Подтвердите, пожалуйста, ваш email.", "verify_btn": "Подтвердить email"},
    "uz": {"reset_s": "ChatFlow parolini tiklash", "reset_t": "Parolni tiklash",
           "reset_b": "Kimdir (umid qilamizki, siz) ChatFlow hisobingiz parolini tiklashni so'radi. Havola 1 soat amal qiladi.",
           "reset_btn": "Yangi parol o'rnatish",
           "verify_s": "Emailingizni tasdiqlang — ChatFlow", "verify_t": "Emailingizni tasdiqlang",
           "verify_b": "ChatFlow'ga xush kelibsiz! Iltimos, email manzilingizni tasdiqlang.", "verify_btn": "Emailni tasdiqlash"},
    "tj": {"reset_s": "Барқарор кардани пароли ChatFlow", "reset_t": "Барқарор кардани парол",
           "reset_b": "Касе (умедворем, шумо) барқарор кардани пароли ҳисоби ChatFlow-ро дархост кард. Пайванд 1 соат эътибор дорад.",
           "reset_btn": "Пароли нав гузоштан",
           "verify_s": "Email-и худро тасдиқ кунед — ChatFlow", "verify_t": "Email-ро тасдиқ кунед",
           "verify_b": "Ба ChatFlow хуш омадед! Лутфан суроғаи email-и худро тасдиқ кунед.", "verify_btn": "Тасдиқи email"},
}


def _mail_bg(cfg: dict, to: str, subject: str, text: str, html: str) -> None:
    try:
        services.send_email(cfg, to, subject, text, html)
    except Exception:  # noqa: BLE001
        log.exception("email yuborilmadi: %s", to)


def _send_verify(background: BackgroundTasks, cfg: dict, user: User, db: Session) -> None:
    """Emailga 6 xonali tasdiqlash kodi yuboradi (15 daqiqa amal qiladi)."""
    code = reports.new_code(user)
    db.commit()
    subject, text, body = reports.code_email(user.lang, code)
    background.add_task(_mail_bg, cfg, user.email, subject, text, body)


def _untoken(token: str, kind: str, max_age: int) -> dict:
    try:
        data = _signer.loads(token, max_age=max_age)
    except (BadSignature, SignatureExpired):
        err("token_invalid")
    if not isinstance(data, dict) or data.get("k") != kind:
        err("token_invalid")
    return data


@app.get("/api/auth/config")
def auth_config(db: Session = Depends(get_db)):
    return {"google": _google_ready(db), "email": bool(services.smtp_config(db)),
            "telegram": get_setting(db, "telegram_username")}


@app.post("/api/auth/forgot")
def forgot(background: BackgroundTasks, body: dict = Body(...), db: Session = Depends(get_db)):
    cfg = services.smtp_config(db)
    if not cfg:
        return {"sent": False}
    user = db.scalar(select(User).where(User.email == str(body.get("email") or "").strip().lower()))
    if user and not user.is_blocked:  # foydalanuvchi bor-yo'qligini oshkor qilmaymiz
        tx = EMAIL_TEXT.get(user.lang, EMAIL_TEXT["en"])
        token = _signer.dumps({"k": "reset", "uid": user.id, "ph": user.password_hash[-16:]})
        url = f"{settings.APP_URL}/reset?token={token}"
        background.add_task(_mail_bg, cfg, user.email, tx["reset_s"], f"{tx['reset_b']}\n\n{url}",
                            services.email_html(tx["reset_t"], tx["reset_b"], tx["reset_btn"], url))
    return {"sent": True}


@app.post("/api/auth/reset")
def reset_password(request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    data = _untoken(str(body.get("token") or ""), "reset", 3600)
    user = db.get(User, data.get("uid"))
    # Parol bir marta almashtirilgach, eski havola ishlamaydi
    if not user or user.password_hash[-16:] != data.get("ph") or user.is_blocked:
        err("token_invalid")
    password = str(body.get("password") or "")
    if len(password) < 8:
        err("password_short")
    user.password_hash = hash_password(password)
    user.email_verified = True
    user.last_login_at = utcnow()
    db.commit()
    request.session.clear()
    request.session["uid"] = user.id
    return {"user": user_json(user)}


@app.post("/api/auth/verify/send")
def verify_send(background: BackgroundTasks, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cfg = services.smtp_config(db)
    if not cfg:
        err("email_disabled")
    if user.email_verified:
        return {"ok": True, "verified": True}
    wait = reports.resend_wait(user)
    if wait:
        return {"ok": False, "wait": wait}
    _send_verify(background, cfg, user, db)
    return {"ok": True, "wait": int(reports.CODE_RESEND.total_seconds())}


@app.post("/api/auth/verify")
def verify_code(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Emailga yuborilgan 6 xonali kod bilan tasdiqlash."""
    if user.email_verified:
        return {"user": user_json(user)}
    problem = reports.check_code(user, str(body.get("code") or ""))
    if problem:
        db.commit()  # urinishlar soni saqlanadi
        err(problem)
    user.email_verified = True
    db.commit()
    return {"user": user_json(user)}


@app.get("/email/unsubscribe", response_class=HTMLResponse)
def email_unsubscribe(token: str = "", db: Session = Depends(get_db)):
    user = reports.unsubscribe(db, token)
    t = reports.tx(user.lang if user else "ru")
    msg = t["unsub_ok"] if user else "Link is invalid."
    return HTMLResponse(f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ChatFlow</title><body style="margin:0;display:grid;place-items:center;min-height:100vh;background:#f4f4f6;font-family:Inter,Arial,sans-serif">
<div style="background:#fff;border-radius:24px;padding:36px 28px;max-width:420px;margin:16px;text-align:center;color:#111114">
<div style="font-size:22px;font-weight:800;font-style:italic">Chat<span style="color:#e5161f">Flow</span></div>
<p style="font-size:15px;line-height:1.6;color:#3a3a42;margin:18px 0 22px">{html_escape(msg)}</p>
<a href="/app/settings" style="display:inline-block;background:#e5161f;color:#fff;text-decoration:none;font-weight:700;padding:12px 22px;border-radius:12px">ChatFlow →</a></div></body>""")


@app.get("/verify-email")
def verify_email(token: str = "", db: Session = Depends(get_db)):
    try:
        data = _signer.loads(token, max_age=7 * 86400)
        user = db.get(User, data.get("uid")) if data.get("k") == "verify" else None
    except (BadSignature, SignatureExpired):
        user = None
    if not user or user.email != data.get("e"):
        return RedirectResponse("/app?verified=0", status_code=303)
    user.email_verified = True
    db.commit()
    return RedirectResponse("/app?verified=1", status_code=303)


# ---------------------------------------------------------------- Google orqali kirish

def _google_ready(db: Session) -> bool:
    return bool(get_setting(db, "google_client_id") and services.get_secret(db, "google_client_secret"))


def _google_redirect() -> str:
    return f"{settings.APP_URL}/auth/google/callback"


@app.get("/auth/google")
def google_start(request: Request, db: Session = Depends(get_db)):
    if not _google_ready(db):
        return RedirectResponse("/login?error=google", status_code=303)
    state = secrets.token_urlsafe(24)
    request.session["google_state"] = state
    params = {"client_id": get_setting(db, "google_client_id"), "redirect_uri": _google_redirect(),
              "response_type": "code", "scope": "openid email profile", "state": state, "prompt": "select_account"}
    return RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params), status_code=302)


@app.get("/auth/google/callback")
def google_callback(request: Request, code: str = "", state: str = "", db: Session = Depends(get_db)):
    expected = request.session.pop("google_state", None)
    if not code or not expected or state != expected or not _google_ready(db):
        return RedirectResponse("/login?error=google", status_code=303)
    try:
        tok = _http.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": get_setting(db, "google_client_id"),
            "client_secret": services.get_secret(db, "google_client_secret"),
            "redirect_uri": _google_redirect(), "grant_type": "authorization_code"}).json()
        info = _http.get("https://openidconnect.googleapis.com/v1/userinfo",
                         headers={"Authorization": f"Bearer {tok['access_token']}"}).json()
    except (httpx.HTTPError, KeyError, ValueError):
        return RedirectResponse("/login?error=google", status_code=303)
    email = str(info.get("email") or "").lower()
    if not info.get("sub") or not email or not info.get("email_verified"):
        return RedirectResponse("/login?error=google", status_code=303)
    user = db.scalar(select(User).where(User.google_sub == info["sub"])) or \
        db.scalar(select(User).where(User.email == email))
    if user and user.is_blocked:
        return RedirectResponse("/login?error=blocked", status_code=303)
    if not user:
        user = User(email=email, name=str(info.get("name") or "")[:120], password_hash=hash_password(secrets.token_urlsafe(24)),
                    lang=detect_lang(request), plan="trial", plan_expires_at=utcnow() + timedelta(days=TRIAL_DAYS),
                    onboarding_json='{"pending": true}')
        if email in _admin_emails():
            user.is_admin = True
        db.add(user)
    user.google_sub = info["sub"]
    user.email_verified = True
    user.last_login_at = utcnow()
    db.commit()
    request.session.clear()
    request.session["uid"] = user.id
    return RedirectResponse("/welcome" if (onboarding_of(user) or {}).get("pending") else "/app", status_code=303)


# ---------------------------------------------------------------- integratsiyalar (AI, Telegram)

def _integrations_json(db: Session, acc: IGAccount) -> dict:
    return {"ai_enabled": acc.ai_enabled, "ai_prompt": acc.ai_prompt, "ai_available": services.ai_available(db),
            "ai_collect_leads": acc.ai_collect_leads, "ai_name": acc.ai_name or "", "ai_crm": acc.ai_crm,
            "ai_handoff": acc.ai_handoff, "ai_followup_hours": acc.ai_followup_hours or 0,
            "telegram": {"connected": bool(acc.tg_chat_id), "chat": acc.tg_chat_title,
                         "two_way": settings.APP_URL.startswith("https://"), "bot": acc.tg_bot_username or ""},
            "tg_notify_leads": acc.tg_notify_leads, "tg_notify_inbox": acc.tg_notify_inbox,
            "tg_notify_all": acc.tg_notify_all, "tg_channel": channels.channel_json(acc), "cargo": cargo.enabled(acc),
            "instagram": {"username": acc.username, "active": acc.active, "picture_url": acc.picture_url},
            "products": db.scalar(select(func.count(Product.id)).where(Product.account_id == acc.id)) or 0,
            "webhook_flows": [{"id": f.id, "name": f.name} for f in acc.flows if '"webhook"' in (f.graph_json or "")]}


@app.get("/api/accounts/{account_id}/integrations")
def integrations_get(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _integrations_json(db, owned_account(db, user, account_id))


@app.put("/api/accounts/{account_id}/integrations")
def integrations_save(account_id: int, body: dict = Body(...), user: User = Depends(owner_user),
                      db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    if "ai_prompt" in body:
        acc.ai_prompt = str(body["ai_prompt"] or "")[:8000]
    if "ai_name" in body:
        acc.ai_name = str(body["ai_name"] or "").strip()[:80]
    if "ai_followup_hours" in body:
        try:
            acc.ai_followup_hours = max(0, min(int(body["ai_followup_hours"] or 0), 20))
        except (TypeError, ValueError):
            err("bad_value")
    for key in ("ai_enabled", "ai_collect_leads", "ai_crm", "ai_handoff", "tg_notify_leads", "tg_notify_inbox",
                "tg_notify_all"):
        if key in body:
            setattr(acc, key, bool(body[key]))
    db.commit()
    return _integrations_json(db, acc)


def _bot_in_use(db: Session, token: str, column: str) -> bool:
    """Bot tokeni boshqa vazifada (xabarnoma yoki mijozlar boti) ishlatilyaptimi — har qanday akkauntda."""
    col = getattr(IGAccount, column)
    for enc in db.scalars(select(col).where(col != "")):
        try:
            if decrypt(enc) == token:
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


@app.post("/api/accounts/{account_id}/telegram")
def telegram_connect(account_id: int, body: dict = Body(...), user: User = Depends(owner_user),
                     db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    token = str(body.get("bot_token") or "").strip()
    if not token or ":" not in token:
        err("tg_invalid")
    if _bot_in_use(db, token, "tgc_bot_token_enc"):
        err("tg_same_bot")  # bu bot mijozlar boti sifatida ulangan — webhook'ini olib qo'ymaylik
    acc.tg_secret = secrets.token_urlsafe(24)
    try:
        chat_id, title = services.telegram_connect(token, tgbot.webhook_url(acc), acc.tg_secret)
    except services.TelegramError as e:
        err("tg_no_chat" if str(e) == "no_chat" else "tg_invalid")
    acc.tg_bot_token_enc = encrypt(token)
    acc.tg_chat_id = chat_id
    acc.tg_chat_title = title[:255]
    acc.tg_bot_username = services.LAST_BOT_USERNAME[:64]
    db.commit()
    services.telegram_send(acc.tg_bot_token_enc, chat_id, f"✅ ChatFlow: @{acc.username}\n\n{tgbot.t(acc, 'help')}")
    return _integrations_json(db, acc)


@app.delete("/api/accounts/{account_id}/telegram")
def telegram_disconnect(account_id: int, user: User = Depends(owner_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    if acc.tg_bot_token_enc:
        try:
            services.telegram_call(acc.tg_bot_token_enc, "deleteWebhook")
        except (services.TelegramError, ValueError):
            pass
    acc.tg_bot_token_enc, acc.tg_chat_id, acc.tg_chat_title, acc.tg_secret = "", "", "", ""
    db.commit()
    return _integrations_json(db, acc)


@app.post("/api/accounts/{account_id}/tg-channel")
def tg_channel_connect(account_id: int, body: dict = Body(...), user: User = Depends(owner_user),
                       db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    token = str(body.get("bot_token") or "").strip()
    if not token or ":" not in token or len(token) > 100:
        err("tg_invalid")
    if _bot_in_use(db, token, "tg_bot_token_enc"):
        err("tg_same_bot")  # xabarnoma boti bilan bir xil bo'lmasin — bitta botga bitta webhook
    if not settings.APP_URL.startswith("https://"):
        err("tg_https")
    try:
        me = channels.connect(acc, token)
    except services.TelegramError:
        err("tg_invalid")
    username = str(me.get("username") or "")[:64]
    other = db.scalar(select(IGAccount).where(IGAccount.tgc_bot_username == username, IGAccount.id != acc.id))
    if username and other:
        err("tg_bot_taken")
    acc.tgc_bot_token_enc = encrypt(token)
    acc.tgc_bot_username = username
    acc.tgc_bot_name = str(me.get("first_name") or "")[:120]
    db.commit()
    return _integrations_json(db, acc)


@app.delete("/api/accounts/{account_id}/tg-channel")
def tg_channel_disconnect(account_id: int, user: User = Depends(owner_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    if acc.tgc_bot_token_enc:
        try:
            services.telegram_call(acc.tgc_bot_token_enc, "deleteWebhook")
        except (services.TelegramError, ValueError):
            pass
    acc.tgc_bot_token_enc, acc.tgc_bot_username, acc.tgc_bot_name, acc.tgc_secret = "", "", "", ""
    acc.tgc_business_json = ""
    db.commit()
    return _integrations_json(db, acc)


@app.post("/api/accounts/{account_id}/ai/test")
def ai_test(account_id: int, body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    if not services.ai_available(db):
        err("ai_unavailable")
    history = []
    for row in (body.get("messages") or [])[-16:]:
        role = "assistant" if (row or {}).get("role") == "assistant" else "user"
        text = str((row or {}).get("content") or "").strip()[:1000]
        if text:
            history.append({"role": role, "content": text})
    if body.get("message"):
        history.append({"role": "user", "content": str(body["message"]).strip()[:1000]})
    if not history or history[-1]["role"] != "user":
        err("empty")
    overrides = {k: body.get(k) for k in ("prompt", "name", "collect_leads", "crm", "handoff")}
    res = aimanager.simulate(db, acc, history, str(body.get("stage") or "") or None, overrides)
    if not res:
        err("ai_failed")
    return {**res, "answer": res["reply"], "products": [_product_json(p) for p in res["products"]]}


# ---------------------------------------------------------------- jonli chat (Inbox)

def _owned_contact(db: Session, user: User, contact_id: int) -> Contact:
    c = db.get(Contact, contact_id)
    if not c or c.account.user_id != ws_id(user):
        err("not_found", 404)
    return c


def _conv_json(c: Contact) -> dict:
    left = None
    if c.can_message() and c.channel != "tg":
        left = max(0, round(24 - (utcnow() - c.last_inbound_at).total_seconds() / 3600, 1))
    return {**contact_json(c), "preview": c.last_message_preview, "last_message_at": iso(c.last_message_at),
            "unread": c.unread or 0, "bot_paused": c.bot_paused(), "bot_paused_until": iso(c.bot_paused_until),
            "can_message": c.can_message(), "window_left_h": left}


INBOX_TABS = ("all", "unread", "mine", "human")


def _inbox_filter(stmt, tab: str, user: User):
    if tab == "unread":
        return stmt.where(Contact.unread > 0)
    if tab == "mine":
        return stmt.where(Contact.assigned_to == user.id)
    if tab == "human":
        return stmt.where(Contact.bot_paused_until > utcnow())
    return stmt


@app.get("/api/inbox")
def inbox_list(account_id: int, background: BackgroundTasks, q: str = "", tab: str = "all",
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    background.add_task(engine_refresh_avatars, acc.id)
    base = select(Contact).where(Contact.account_id == acc.id, Contact.last_message_at.is_not(None))
    if q.strip():
        like = f"%{q.strip().lower()}%"
        base = base.where(or_(func.lower(Contact.username).like(like), func.lower(Contact.name).like(like),
                              func.lower(Contact.last_message_preview).like(like)))
    stmt = _inbox_filter(base, tab if tab in INBOX_TABS else "all", user)
    rows = db.scalars(stmt.order_by(Contact.last_message_at.desc()).limit(100)).all()
    counts = {k: db.scalar(select(func.count()).select_from(_inbox_filter(base, k, user).subquery())) or 0
              for k in INBOX_TABS}
    return {"items": [_conv_json(c) for c in rows], "counts": counts,
            "unread": db.scalar(select(func.coalesce(func.sum(Contact.unread), 0)).where(Contact.account_id == acc.id)) or 0}


@app.get("/api/inbox/{contact_id}")
def inbox_thread(contact_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _owned_contact(db, user, contact_id)
    if not c.history_synced:
        engine_sync_history(db, c.account, c)
    msgs = db.scalars(select(Message).where(Message.contact_id == c.id)
                      .order_by(Message.created_at.desc(), Message.id.desc()).limit(200)).all()
    if c.unread:
        c.unread = 0
        db.commit()
    authors = {u.id: u for u in db.scalars(select(User).where(User.id.in_({m.user_id for m in msgs if m.user_id})))}

    def author(m):
        u = authors.get(m.user_id) if m.user_id else None
        return {"name": u.name or u.email.split("@")[0], "avatar_url": avatar_url(u)} if u else None
    return {"contact": _conv_json(c),
            "messages": [{"id": m.id, "direction": m.direction, "source": m.source, "text": m.text,
                          "created_at": iso(m.created_at), "author": author(m)} for m in reversed(msgs)]}


@app.post("/api/inbox/{contact_id}/sync")
def inbox_sync(contact_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _owned_contact(db, user, contact_id)
    added = engine_sync_history(db, c.account, c)
    return {"added": added, **inbox_thread(contact_id, user, db)}


@app.post("/api/inbox/{contact_id}/send")
def inbox_send(contact_id: int, body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _owned_contact(db, user, contact_id)
    text = str(body.get("text") or "").strip()
    if not text or len(text) > 1000:
        err("message_text")
    if not is_active(user.workspace):
        err("plan_inactive")
    if not c.can_message():
        err("window_closed")
    try:
        channels.send(db, c.account, c, {"text": text})
    except ig.IGError as e:
        err(f"ig:{e}"[:200])
    log_event(db, c.account, c, "agent_reply", "", text)
    record_message(db, c.account_id, c, "out", text, "agent")
    last = db.scalar(select(Message).where(Message.contact_id == c.id).order_by(Message.id.desc()).limit(1))
    if last and last.source == "agent":
        last.user_id = user.id
        db.commit()
    if body.get("pause", True):
        until = utcnow() + timedelta(minutes=60)
        if not c.bot_paused_until or c.bot_paused_until < until:
            c.bot_paused_until = until
        db.commit()
    return inbox_thread(contact_id, user, db)


@app.get("/api/accounts/{account_id}/quick-replies")
def quick_replies_get(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    return {"items": json.loads(acc.quick_replies_json or "[]")}


@app.put("/api/accounts/{account_id}/quick-replies")
def quick_replies_save(account_id: int, body: dict = Body(...), user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    items = []
    for r in (body.get("items") or [])[:30]:
        title, text = str((r or {}).get("title") or "").strip()[:40], str((r or {}).get("text") or "").strip()[:1000]
        if text:
            items.append({"title": title or text[:24], "text": text})
    acc.quick_replies_json = json.dumps(items, ensure_ascii=False)
    db.commit()
    return {"items": items}


@app.post("/api/inbox/{contact_id}/pause")
def inbox_pause(contact_id: int, body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _owned_contact(db, user, contact_id)
    minutes = max(0, min(int(body.get("minutes") or 0), 60 * 24 * 30))
    c.bot_paused_until = utcnow() + timedelta(minutes=minutes) if minutes else None
    db.commit()
    return _conv_json(c)


# ---------------------------------------------------------------- rassilka

def _broadcast_replies(db: Session, b: Broadcast) -> int:
    """Rassilkadan keyin 3 kun ichida javob yozgan qabul qiluvchilar soni."""
    end = (b.finished_at or utcnow()) + timedelta(minutes=1)
    recipients = select(EventLog.contact_id).where(
        EventLog.account_id == b.account_id, EventLog.kind == "broadcast",
        EventLog.created_at >= b.created_at, EventLog.created_at <= end)
    return db.scalar(select(func.count(func.distinct(Message.contact_id))).where(
        Message.account_id == b.account_id, Message.direction == "in", Message.contact_id.in_(recipients),
        Message.created_at > b.created_at, Message.created_at <= b.created_at + timedelta(days=3))) or 0


def _broadcast_json(b: Broadcast, db: Session | None = None) -> dict:
    replies = _broadcast_replies(db, b) if db is not None and b.sent else 0
    return {"id": b.id, "text": b.text, "tag": b.tag, "stage": b.stage or "", "status": b.status, "total": b.total,
            "sent": b.sent, "failed": b.failed, "replies": replies, "channel": b.channel or "ig",
            "reply_rate": round(replies * 100 / b.sent) if b.sent else 0,
            "buttons": json.loads(b.buttons_json or "[]"),
            "created_at": iso(b.created_at), "finished_at": iso(b.finished_at)}


@app.get("/api/broadcasts")
def broadcasts_list(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    rows = db.scalars(select(Broadcast).where(Broadcast.account_id == acc.id).order_by(Broadcast.id.desc()).limit(50)).all()
    items = [_broadcast_json(b, db) for b in rows]
    since = utcnow() - timedelta(days=30)
    recent = [i for b, i in zip(rows, items) if b.created_at >= since]
    sent = sum(i["sent"] for i in recent)
    replies = sum(i["replies"] for i in recent)
    return {"items": items, "stats": {"count": len(recent), "sent": sent, "replies": replies,
                                      "reply_rate": round(replies * 100 / sent) if sent else 0}}


@app.get("/api/broadcasts/audience")
def broadcasts_audience(account_id: int, tag: str = "", stage: str = "", channel: str = "ig",
                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    channel = "tg" if channel == "tg" else "ig"
    window = broadcast_window(db, acc.id, channel)
    tag, stage = tag.strip(), stage.strip()
    tags: Counter = Counter()
    stages: Counter = Counter()
    soon = 0
    closing = utcnow() - timedelta(hours=20)
    for c in window:
        tags.update(set(c.tags))
        stages[c.stage or ""] += 1
        if channel == "ig" and c.last_inbound_at and c.last_inbound_at < closing:
            soon += 1
    return {"eligible": len(broadcast_audience(db, acc.id, tag, stage, channel)), "window": len(window),
            "closing_soon": soon, "channel": channel, "tg_connected": bool(acc.tgc_bot_token_enc),
            "total": db.scalar(select(func.count(Contact.id)).where(Contact.account_id == acc.id)) or 0,
            "tags": [{"tag": k, "n": n} for k, n in tags.most_common(30) if k],
            "stages": [{**s, "n": stages.get(s["id"], 0)} for s in crm.get_stages(acc)]}


@app.post("/api/broadcasts")
def broadcasts_create(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    if not is_active(user.workspace):
        err("plan_inactive")
    text = str(body.get("text") or "").strip()
    buttons = []
    for b in (body.get("buttons") or [])[:3]:
        title, url = str(b.get("title") or "").strip(), str(b.get("url") or "").strip()
        if not title and not url:
            continue
        if not title or len(title) > 20:
            err("button_title")
        if not url.startswith(("https://", "http://")):
            err("button_url")
        buttons.append({"title": title, "url": url})
    if not text or len(text) > (640 if buttons else 1000):
        err("message_text")
    if db.scalar(select(Broadcast).where(Broadcast.account_id == acc.id, Broadcast.status == "running")):
        err("broadcast_running")
    tag = str(body.get("tag") or "").strip()[:40]
    stage = str(body.get("stage") or "").strip()[:40]
    channel = "tg" if body.get("channel") == "tg" else "ig"
    audience = broadcast_audience(db, acc.id, tag, stage, channel)
    if not audience:
        err("no_audience")
    b = Broadcast(account_id=acc.id, text=text, tag=tag, stage=stage, total=len(audience), channel=channel,
                  buttons_json=json.dumps(buttons, ensure_ascii=False))
    db.add(b)
    db.commit()
    threading.Thread(target=run_broadcast, args=(b.id,), daemon=True).start()
    return _broadcast_json(b)


# ---------------------------------------------------------------- kargo moduli

def _cargo_overview(db: Session, acc: IGAccount) -> dict:
    agg = db.execute(select(CargoParcel.status, func.count(CargoParcel.id), func.coalesce(func.sum(CargoParcel.weight), 0))
                     .where(CargoParcel.account_id == acc.id).group_by(CargoParcel.status)).all()
    stats = {st: n for st, n, _ in agg}
    weights = {st: round(float(kg or 0), 1) for st, _, kg in agg}
    rows = db.execute(select(CargoParcel.batch, CargoParcel.status, func.count(CargoParcel.id),
                             func.coalesce(func.sum(CargoParcel.weight), 0), func.max(CargoParcel.status_at))
                      .where(CargoParcel.account_id == acc.id, CargoParcel.batch != "")
                      .group_by(CargoParcel.batch, CargoParcel.status)).all()
    batches: dict[str, dict] = {}
    for batch, status, n, kg, at in rows:
        b = batches.setdefault(batch, {"batch": batch, "count": 0, "weight": 0.0, "statuses": {}, "updated_at": None})
        b["count"] += n
        b["weight"] = round(b["weight"] + float(kg or 0), 2)
        b["statuses"][status] = n
        if at and (not b["updated_at"] or iso(at) > b["updated_at"]):
            b["updated_at"] = iso(at)
    for b in batches.values():  # partiyaning asosiy statusi — eng ko'p posilkadagisi
        b["status"] = max(b["statuses"].items(), key=lambda x: x[1])[0]
    items = sorted(batches.values(), key=lambda b: b["updated_at"] or "", reverse=True)
    return {"settings": cargo.settings(acc), "statuses": list(cargo.STATUSES),
            "stats": {s: stats.get(s, 0) for s in cargo.STATUSES},
            "weights": {s: weights.get(s, 0) for s in cargo.STATUSES}, "batches": items[:100]}


@app.get("/api/cargo")
def cargo_get(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _cargo_overview(db, owned_account(db, user, account_id))


@app.put("/api/cargo/settings")
def cargo_settings(body: dict = Body(...), user: User = Depends(owner_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    res = cargo.save_settings(acc, body)
    if isinstance(res, str):
        err(res)
    db.commit()
    return _cargo_overview(db, acc)


def _owner_json(c: Contact | None) -> dict | None:
    return {"id": c.id, "name": c.name or (f"@{c.username}" if c.username else ""), "channel": c.channel,
            "phone": c.fields.get("phone") or ""} if c else None


@app.get("/api/cargo/parcels")
def cargo_parcels(account_id: int, q: str = "", status: str = "", batch: str = "", offset: int = 0, limit: int = 50,
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Posilkalar ro'yxati (offset/limit — cheksiz aylantirish uchun). q mijoz kodiga to'liq mos kelsa — mijoz kartasi."""
    acc = owned_account(db, user, account_id)
    stmt = select(CargoParcel).where(CargoParcel.account_id == acc.id)
    client = None
    if q.strip():
        code = cargo.norm_code(acc, q)
        exact = db.scalar(select(func.count(CargoParcel.id)).where(CargoParcel.account_id == acc.id,
                                                                   CargoParcel.client_code == code))
        if exact:  # mijoz kodi bilan qidirildi — faqat uning posilkalari va umumiy karta
            stmt = stmt.where(CargoParcel.client_code == code)
            agg = db.execute(select(CargoParcel.status, func.count(CargoParcel.id), func.coalesce(func.sum(CargoParcel.weight), 0))
                             .where(CargoParcel.account_id == acc.id, CargoParcel.client_code == code)
                             .group_by(CargoParcel.status)).all()
            client = {"code": code, "contact": _owner_json(cargo.contact_by_code(db, acc.id, code)),
                      "stats": {s: 0 for s in cargo.STATUSES} | {s: n for s, n, _ in agg},
                      "weights": {s: 0 for s in cargo.STATUSES} | {s: round(float(kg or 0), 1) for s, _, kg in agg}}
        else:
            like = f"%{q.strip().upper()}%"
            stmt = stmt.where(or_(CargoParcel.track.like(like), CargoParcel.client_code.like(like)))
    if status in cargo.STATUSES:
        stmt = stmt.where(CargoParcel.status == status)
    if batch:
        stmt = stmt.where(CargoParcel.batch == batch)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(CargoParcel.id.desc()).offset(max(0, offset)).limit(max(1, min(limit, 100)))).all()
    owners = {code: _owner_json(cargo.contact_by_code(db, acc.id, code)) for code in {p.client_code for p in rows if p.client_code}}
    return {"items": [cargo.parcel_json(p, owners.get(p.client_code)) for p in rows], "total": total, "client": client}


@app.post("/api/cargo/import")
async def cargo_import(account_id: int = Form(...), file: UploadFile = File(...), mapping: str = Form(""),
                       batch: str = Form(""), status: str = Form("china"), kind: str = Form("parcels"),
                       user: User = Depends(owner_user),
                       db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        err("file_too_large")
    try:
        rows = cargo.read_table(data, file.filename or "")
    except ValueError:
        err("bad_file")
    kind = "clients" if kind == "clients" else "parcels"
    if not mapping:  # 1-qadam: ustunlarni ko'rsatamiz va taxmin qilamiz
        keys = ("code", "name", "phone") if kind == "clients" else ("track", "code", "weight")
        g = cargo.guess(rows[0], keys)
        # posilka importiga mijozlar fayli tashlandi (trek ustuni yo'q, ism/telefon bor) — ogohlantiramiz
        cl = cargo.guess(rows[0], ("name", "phone"))
        looks_clients = kind == "parcels" and "track" not in g and len(cl) == 2
        return {"columns": rows[0], "preview": rows[1:6], "rows": len(rows) - 1, "guess": g, "looks_clients": looks_clients}
    try:
        m = {k: int(v) for k, v in json.loads(mapping).items() if v is not None and str(v) != ""}
    except (ValueError, TypeError, AttributeError):
        err("bad_mapping")
    if kind == "clients":
        if "code" not in m:
            err("cargo_code_column")
        return {**cargo.import_clients(db, acc, rows, m), **_cargo_overview(db, acc)}
    if "track" not in m:
        err("cargo_track_column")
    if not cargo.looks_like_tracks(rows, m["track"]):
        err("cargo_not_tracks")
    if status not in cargo.STATUSES:
        err("bad_status")
    res = cargo.import_rows(db, acc, rows, m, batch.strip()[:40], status)
    return {**res, **_cargo_overview(db, acc)}


@app.get("/api/cargo/clients")
def cargo_clients(account_id: int, q: str = "", offset: int = 0, limit: int = 50, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    return {**cargo.clients(db, acc, q, offset, limit), "pending": cargo.pending(db, acc) if offset == 0 else []}


@app.post("/api/cargo/clients/{contact_id}/confirm")
def cargo_client_confirm(contact_id: int, body: dict = Body(...), user: User = Depends(current_user),
                         db: Session = Depends(get_db)):
    """Eski mijoz kodini yangi chatga bog'lash so'rovi: menejer tasdiqlaydi yoki rad etadi."""
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    c = db.get(Contact, contact_id)
    if not c or c.account_id != acc.id:
        raise HTTPException(404)
    return {"result": cargo.confirm_link(db, acc, c, bool(body.get("ok"))), "pending": cargo.pending(db, acc)}


@app.post("/api/cargo/clients")
def cargo_client_add(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Ofisga o'zi kelgan mijozni qo'lda qo'shish: ism + telefon -> yangi kod (yoki ko'rsatilgan kod)."""
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    name, phone = str(body.get("name") or "").strip()[:120], str(body.get("phone") or "").strip()[:40]
    if not name or not crm.plausible_phone(phone):
        err("cargo_client")
    key = cargo.phone_key(phone)
    if any(cargo.phone_key(c.fields.get("phone") or "") == key for c in cargo._coded(db, acc.id)):
        err("cargo_phone_taken")
    code = cargo.norm_code(acc, str(body.get("code") or "")) if body.get("code") else ""
    if code and cargo.contact_by_code(db, acc.id, code):
        err("cargo_code_taken")
    c = Contact(account_id=acc.id, igsid=f"manual:{secrets.token_hex(8)}", name=name)
    c.fields = {"name": name, "phone": phone, **({"cargo_code": code} if code else {})}
    db.add(c)
    db.commit()
    code = cargo.assign_code(db, acc, c) if not code else code
    return {"code": code, **cargo.clients(db, acc, "", 0, 50)}


@app.post("/api/cargo/status")
def cargo_status(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Partiya yoki bitta posilka statusini o'zgartirish; o'zgarganlar egalariga xabar boradi."""
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    status = str(body.get("status") or "")
    if status not in cargo.STATUSES:
        err("bad_status")
    stmt = select(CargoParcel).where(CargoParcel.account_id == acc.id)
    if body.get("parcel_id"):
        stmt = stmt.where(CargoParcel.id == int(body["parcel_id"]))
    elif str(body.get("client_code") or "").strip():  # mijozning hamma posilkasi (masalan, hammasini berish)
        stmt = stmt.where(CargoParcel.client_code == cargo.norm_code(acc, str(body["client_code"])))
        if body.get("from_status") in cargo.STATUSES:
            stmt = stmt.where(CargoParcel.status == body["from_status"])
    elif str(body.get("batch") or "").strip():
        stmt = stmt.where(CargoParcel.batch == str(body["batch"]).strip())
    else:
        err("bad_value")
    changed = cargo.set_status(db, acc, db.scalars(stmt).all(), status)
    if body.get("notify", True) and is_active(user.workspace):
        cargo.notify_async(acc.id, changed)
    return {"changed": len(changed), **_cargo_overview(db, acc)}


@app.delete("/api/cargo/parcels/{parcel_id}")
def cargo_parcel_delete(parcel_id: int, user: User = Depends(owner_user), db: Session = Depends(get_db)):
    p = db.get(CargoParcel, parcel_id)
    if not p:
        err("not_found", 404)
    owned_account(db, user, p.account_id)
    db.delete(p)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- mahsulot katalogi

def _product_json(p: Product) -> dict:
    return {"id": p.id, "name": p.name, "price": p.price, "description": p.description, "image": p.image,
            "image_url": catalog.image_url(p), "url": p.url, "active": p.active, "sort": p.sort}


def _owned_product(db: Session, user: User, product_id: int) -> Product:
    p = db.get(Product, product_id)
    if not p or db.get(IGAccount, p.account_id).user_id != ws_id(user):
        err("not_found", 404)
    return p


def _apply_product(p: Product, body: dict) -> None:
    if "name" in body:
        name = str(body["name"] or "").strip()[:80]
        if not name:
            err("product_name")
        p.name = name
    for key, limit in (("price", 60), ("description", 1000)):
        if key in body:
            setattr(p, key, str(body[key] or "").strip()[:limit])
    for key in ("image", "url"):
        if key in body:
            val = str(body[key] or "").strip()[:500]
            if val and key == "url" and not val.startswith(("https://", "http://")):
                err("button_url")
            setattr(p, key, val)
    if "active" in body:
        p.active = bool(body["active"])
    if "sort" in body:
        p.sort = int(body["sort"] or 0)


@app.get("/api/products")
def products_list(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    rows = db.scalars(select(Product).where(Product.account_id == acc.id).order_by(Product.sort, Product.id)).all()
    # 30 kunlik statistika: AI kartochkani necha marta yubordi, necha marta "Buyurtma" bosildi
    since = utcnow() - timedelta(days=30)
    events = db.execute(select(EventLog.kind, EventLog.incoming, EventLog.detail).where(
        EventLog.account_id == acc.id, EventLog.created_at >= since,
        EventLog.kind.in_(("ai_reply", "click"))).order_by(EventLog.id.desc()).limit(5000)).all()
    shown: Counter = Counter()
    orders: Counter = Counter()
    for kind, incoming, detail in events:
        if kind == "click" and (incoming or "").startswith("[🛒 "):
            orders[(detail or "").strip()] += 1
        elif kind == "ai_reply" and "🛍 " in (detail or ""):
            for name in (detail or "").rsplit("🛍 ", 1)[1].split(", "):
                shown[name.strip()] += 1
    return {"items": [{**_product_json(p), "shown_30d": shown.get(p.name, 0), "orders_30d": orders.get(p.name, 0)}
                      for p in rows]}


@app.post("/api/products/reorder")
def products_reorder(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    ids = [int(x) for x in (body.get("ids") or []) if str(x).isdigit()]
    rows = {p.id: p for p in db.scalars(select(Product).where(Product.account_id == acc.id))}
    for i, pid in enumerate(ids):
        if pid in rows:
            rows[pid].sort = i
    db.commit()
    return {"ok": True}


@app.post("/api/products")
def product_create(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    if db.scalar(select(func.count(Product.id)).where(Product.account_id == acc.id)) >= products_limit(acc.user):
        err("too_many")
    p = Product(account_id=acc.id, name="")
    _apply_product(p, {"name": body.get("name"), **body})
    db.add(p)
    db.commit()
    catalog.prewarm(p.id)
    return _product_json(p)


@app.put("/api/products/{product_id}")
def product_update(product_id: int, body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _owned_product(db, user, product_id)
    _apply_product(p, body)
    db.commit()
    if {"name", "price", "description"} & set(body):
        catalog.prewarm(p.id)
    return _product_json(p)


@app.delete("/api/products/{product_id}")
def product_delete(product_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _owned_product(db, user, product_id)
    if p.image and not p.image.startswith("http"):
        (UPLOAD_DIR / p.image).unlink(missing_ok=True)
    db.delete(p)
    db.commit()
    return {"ok": True}


@app.post("/api/products/from-post")
def product_image_from_post(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Instagram postining rasmini serverga ko'chiradi (CDN havolalari muddati o'tadi, shuning uchun saqlaymiz)."""
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    media_id = str(body.get("media_id") or "").strip()
    if not media_id.isdigit():
        err("post_image")
    try:
        m = ig.get_media(decrypt(acc.access_token_enc), media_id)
    except Exception:  # noqa: BLE001
        err("post_image")
    url = ig.media_image_url(m)
    data = ig.fetch_image(url, limit=8 * 1024 * 1024) if url else None
    if not data:
        err("post_image")
    ext = ".png" if data[1:4] == b"PNG" else ".webp" if data[8:12] == b"WEBP" else ".jpg"
    name = f"{user.id}-{secrets.token_hex(10)}{ext}"
    (UPLOAD_DIR / name).write_bytes(data)
    return {"image": name, "image_url": f"{settings.APP_URL}/uploads/{name}", "caption": (m.get("caption") or "")[:1000]}


IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


@app.post("/api/uploads")
async def upload_image(file: UploadFile = File(...), user: User = Depends(current_user)):
    ext = IMAGE_TYPES.get(file.content_type or "")
    if not ext:
        err("bad_image")
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        err("image_too_large")
    # Fayl haqiqatan rasm ekanini sarlavhasidan tekshiramiz
    if not (data.startswith(b"\xff\xd8") or data.startswith(b"\x89PNG") or data[8:12] == b"WEBP"):
        err("bad_image")
    name = f"{user.id}-{secrets.token_hex(10)}{ext}"
    (UPLOAD_DIR / name).write_bytes(data)
    return {"image": name, "image_url": f"{settings.APP_URL}/uploads/{name}"}


# ---------------------------------------------------------------- jamoa (menejerlar)

def _team_options(db: Session, user: User) -> list[dict]:
    owner = user.workspace
    return [{"id": u.id, "name": u.name or u.email, "role": "owner" if u.id == owner.id else ("ai" if u.is_ai else "manager")}
            for u in [owner, *crm.team_members(db, owner.id)]]


def _member_json(db: Session, owner: User, u: User) -> dict:
    links = []
    for acc in owner.accounts:
        if acc.tg_bot_token_enc:
            linked = db.scalar(select(TeamTg).where(TeamTg.user_id == u.id, TeamTg.account_id == acc.id)) is not None
            link = f"https://t.me/{acc.tg_bot_username}?start={tgbot.start_token(u.id, acc.id)}" if acc.tg_bot_username else ""
            links.append({"account_id": acc.id, "username": acc.username, "linked": linked, "link": link})
    return {"id": u.id, "name": u.name, "email": u.email, "avatar_url": avatar_url(u), "created_at": iso(u.created_at),
            "last_login_at": iso(u.last_login_at), "telegram": links, **_member_stats(db, owner, u)}


def _stage_types(owner: User) -> dict[tuple[int, str], str]:
    return {(a.id, s["id"]): s["type"] for a in owner.accounts for s in crm.get_stages(a)}


def _member_stats(db: Session, owner: User, u: User) -> dict:
    """Mijozlar soni, ochiq/sotilgan bitimlar, muddati o'tgan va bugungi vazifalar."""
    types = _stage_types(owner)
    acc_ids = [a.id for a in owner.accounts]
    rows = db.execute(select(Contact.account_id, Contact.stage).where(
        Contact.assigned_to == u.id, Contact.account_id.in_(acc_ids))).all() if acc_ids else []
    kinds = [types.get((a, st or ""), "") for a, st in rows]
    now = utcnow()
    tasks = db.scalars(select(Note.remind_at).where(Note.created_by == u.id, Note.remind_at.is_not(None),
                                                    Note.done.is_(False))).all()
    return {"assigned": len(rows), "open": kinds.count("open"), "won": kinds.count("won"),
            "overdue": sum(1 for r in tasks if r < now), "tasks": len(tasks)}


@app.get("/api/team")
def team_list(user: User = Depends(owner_user), db: Session = Depends(get_db)):
    acc_ids = [a.id for a in user.accounts]
    types = _stage_types(user)
    unassigned = 0
    if acc_ids:
        rows = db.execute(select(Contact.account_id, Contact.stage).where(
            Contact.account_id.in_(acc_ids), Contact.assigned_to.is_(None), Contact.stage.is_not(None))).all()
        unassigned = sum(1 for a, st in rows if types.get((a, st)) == "open")
    owner = {"id": user.id, "name": user.name, "email": user.email, "avatar_url": avatar_url(user),
             "last_login_at": iso(user.last_login_at), "telegram": [], **_member_stats(db, user, user)}
    return {"members": [_member_json(db, user, m) for m in crm.team_members(db, user.id) if not m.is_ai],
            "owner": owner, "unassigned": unassigned, "auto_assign": user.auto_assign}


@app.post("/api/team")
def team_add(body: dict = Body(...), user: User = Depends(owner_user), db: Session = Depends(get_db)):
    email = str(body.get("email") or "").strip().lower()
    if "@" not in email or len(email) > 255:
        err("email_invalid")
    if db.scalar(select(User).where(User.email == email)):
        err("email_taken")
    if len(crm.team_members(db, user.id)) >= 20:
        err("too_many")
    password = secrets.token_urlsafe(8)
    member = User(email=email, name=str(body.get("name") or "").strip()[:120], password_hash=hash_password(password),
                  lang=user.lang, owner_id=user.id, plan="trial")
    db.add(member)
    db.commit()
    return {**_member_json(db, user, member), "password": password}


@app.post("/api/team/{member_id}/password")
def team_password(member_id: int, user: User = Depends(owner_user), db: Session = Depends(get_db)):
    m = db.get(User, member_id)
    if not m or m.owner_id != user.id:
        err("not_found", 404)
    password = secrets.token_urlsafe(8)
    m.password_hash = hash_password(password)
    db.commit()
    return {"password": password}


@app.delete("/api/team/{member_id}")
def team_remove(member_id: int, user: User = Depends(owner_user), db: Session = Depends(get_db)):
    m = db.get(User, member_id)
    if not m or m.owner_id != user.id:
        err("not_found", 404)
    for c in db.scalars(select(Contact).where(Contact.assigned_to == m.id)):
        c.assigned_to = None
    db.delete(m)
    db.commit()
    return {"ok": True}


@app.put("/api/team/settings")
def team_settings(body: dict = Body(...), user: User = Depends(owner_user), db: Session = Depends(get_db)):
    if "auto_assign" in body:
        user.auto_assign = bool(body["auto_assign"])
    db.commit()
    return {"auto_assign": user.auto_assign}


# ---------------------------------------------------------------- eslatmalar va onboarding

@app.get("/api/reminders")
def reminders(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    stmt = select(Note).where(Note.account_id == acc.id, Note.remind_at.is_not(None), Note.reminded.is_(False))
    if user.is_manager:
        stmt = stmt.where(or_(Note.created_by == user.id, Note.contact_id.in_(
            select(Contact.id).where(Contact.assigned_to == user.id))))
    rows = db.scalars(stmt.order_by(Note.remind_at).limit(20)).all()
    out = []
    for n in rows:
        c = db.get(Contact, n.contact_id)
        out.append({"id": n.id, "text": n.text, "remind_at": iso(n.remind_at), "contact_id": n.contact_id,
                    "contact": (f"@{c.username}" if c and c.username else (c.name if c else "")) or "—"})
    my = db.scalar(select(func.count(Contact.id)).where(Contact.account_id == acc.id, Contact.assigned_to == user.id,
                                                         Contact.stage.is_not(None))) or 0
    return {"items": out, "my_leads": my}


@app.get("/api/onboarding")
def onboarding(account_id: int = 0, user: User = Depends(current_user), db: Session = Depends(get_db)):
    owner = user.workspace
    acc = db.get(IGAccount, account_id) if account_id else None
    if acc and acc.user_id != owner.id:
        acc = None
    acc = acc or (owner.accounts[0] if owner.accounts else None)
    steps = {"instagram": bool(owner.accounts), "products": False, "ai": False, "flow": False,
             "telegram": False, "team": bool(crm.team_members(db, owner.id))}
    if acc:
        steps["products"] = (db.scalar(select(func.count(Product.id)).where(Product.account_id == acc.id)) or 0) > 0
        steps["ai"] = bool(acc.ai_enabled and acc.ai_prompt.strip())
        steps["flow"] = (db.scalar(select(func.count(Flow.id)).where(Flow.account_id == acc.id, Flow.active.is_(True))) or 0) > 0
        steps["telegram"] = bool(acc.tg_chat_id)
    return {"steps": steps, "done": sum(steps.values()), "total": len(steps)}


# ---------------------------------------------------------------- AI bilan ssenariy yaratish

@app.post("/api/flows/generate")
def flow_generate(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    idea = str(body.get("prompt") or "").strip()[:2000]
    if len(idea) < 5:
        err("empty")
    channel = str(body.get("channel") or "ig")
    if channel not in FLOW_CHANNELS:
        err("bad_channel")
    if channel != "ig":
        idea += ("\n\n[This flow is for a Telegram bot" + (" and Instagram Direct" if channel == "all" else "") +
                 ": use only the \"dm\" trigger (no comment/story triggers) and no \"follows\" condition.]")
    if not services.ai_available(db):
        err("ai_unavailable")
    stages = crm.get_stages(acc)
    products = [p.name for p in catalog.active_products(db, acc.id)]
    text, error = services.ai_complete(db, generate_system(user.lang, stages, products), idea, json_mode=True,
                                       task="creative")
    if not text:
        return JSONResponse({"error": "ai_failed", "detail": error or ""}, status_code=400)
    raw = text.strip()
    if raw.startswith("```"):
        raw = raw.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        start, end = raw.index("{"), raw.rindex("}") + 1
        name, graph = normalize_generated(json.loads(raw[start:end]), {s["id"] for s in stages})
    except (ValueError, TypeError):
        return JSONResponse({"error": "ai_failed", "detail": "bad json"}, status_code=400)
    if channel != "ig":
        for n in graph["nodes"]:
            if n["type"] == "trigger" and n["data"].get("kind") in IG_ONLY_TRIGGERS:
                n["data"].update(kind="dm", match=n["data"].get("match") or "contains")
    flow = Flow(account_id=acc.id, name=name, active=False, channel=channel)
    flow.graph = graph
    flow.trigger_kind = graph["nodes"][0]["data"].get("kind", "")
    db.add(flow)
    db.commit()
    return {**flow_summary(flow), "errors": validate_graph(graph, channel)}


# ---------------------------------------------------------------- AI kontent yordamchi

def _draft_json(d: ContentDraft) -> dict:
    try:
        data, params = json.loads(d.data_json or "{}"), json.loads(d.params_json or "{}")
    except ValueError:
        data, params = {}, {}
    return {"id": d.id, "kind": d.kind, "topic": d.topic, "params": params, "data": data,
            "title": data.get("title") or d.topic[:80], "created_at": iso(d.created_at)}


def _owned_draft(db: Session, user: User, draft_id: int) -> ContentDraft:
    d = db.get(ContentDraft, draft_id)
    if not d:
        err("not_found", 404)
    owned_account(db, user, d.account_id)
    return d


@app.get("/api/content")
def content_list(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    rows = db.scalars(select(ContentDraft).where(ContentDraft.account_id == acc.id)
                      .order_by(ContentDraft.id.desc()).limit(60)).all()
    return {"items": [_draft_json(d) for d in rows], "used_today": _content_used(db, acc),
            "daily_limit": content_limit(acc.user), "ai_available": services.ai_available(db),
            "chat_used": _chat_used(db, acc), "chat_limit": chat_limit(acc.user)}


def _content_used(db: Session, acc: IGAccount) -> int:
    """So'nggi 24 soatda ish maydonining barcha akkauntlarida yaratilgan kontent."""
    return db.scalar(select(func.count(ContentDraft.id)).join(IGAccount, IGAccount.id == ContentDraft.account_id).where(
        IGAccount.user_id == acc.user_id, ContentDraft.kind != "chat",
        ContentDraft.created_at >= utcnow() - timedelta(days=1))) or 0


@app.post("/api/content/generate")
def content_generate(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    kind = str(body.get("kind") or "")
    if kind not in content.KINDS:
        err("bad_kind")
    topic = str(body.get("topic") or "").strip()[:1500]
    goal = str(body.get("goal") or "sell")
    goal = goal if goal in content.GOALS else "sell"
    lang = str(body.get("lang") or user.lang)
    lang = lang if lang in LANGS else "ru"
    slides = int(body.get("slides") or 7)
    slides = 1 if slides == 1 else max(3, min(10, slides))  # 1 — bitta reklama posti
    seconds = max(15, min(90, int(body.get("seconds") or 30)))
    if not services.ai_available(db):
        err("ai_unavailable")
    limit = content_limit(acc.user)
    if limit == 0:
        err("plan_locked", 403)  # Pro tarifida AI kontent yo'q — Kreator yoki Business kerak
    if limit is not None and _content_used(db, acc) >= limit:
        err("daily_limit", 429)
    if kind in ("plan", "audit", "review"):
        return _content_extra(db, acc, kind, topic, goal, lang, body)
    products = catalog.active_products(db, acc.id)
    product, has_photo = "", False
    pid = int(body.get("product_id") or 0)
    if pid:
        p = next((x for x in products if x.id == pid), None)
        if p:
            product, has_photo = catalog.catalog_text([p]), bool(p.image)
    if not topic and not product:
        err("empty")
    tid = content.template_id(body.get("template")) if kind == "carousel" else ""
    if tid:  # premium shablon: rasm faqat "odam + sarlavha" dizaynida majburiy, logo ixtiyoriy
        if tid.startswith("face-") and not content._img(body.get("photo")):
            err("need_media")
    elif kind == "carousel" and not (content._img(body.get("photo")) and content._img(body.get("logo"))):
        err("need_media")  # karusel va post doim rasm va logo bilan
    photo, logo = content._img(body.get("photo")), content._img(body.get("logo"))  # foydalanuvchi yuklagan rasmlar
    has_photo = has_photo or bool(photo)
    try:  # akkaunt ovozi uchun so'nggi post matnlari (bo'lmasa ham ishlayveradi)
        captions = [" ".join((m.get("caption") or "").split())[:300]
                    for m in ig.list_media(decrypt(acc.access_token_enc), limit=12) if m.get("caption")]
    except Exception:  # noqa: BLE001
        captions = []
    system = content.system_prompt(kind, lang, goal, slides=slides, seconds=seconds, has_photo=has_photo, template=tid)
    prompt = content.user_prompt(topic, acc.ai_prompt or "", catalog.catalog_parts(products)[0], captions[:6],
                                 acc.username or "", product)
    data, error = None, ""
    for attempt in range(2):  # yaroqsiz JSON bo'lsa bir marta qayta so'raymiz
        ask = prompt if not attempt else prompt + "\n\nIMPORTANT: answer with ONE valid JSON object only, keep texts short."
        # auto rejimida ikkinchi urinish darhol zaxira modelga (Claude) boradi
        text, error = services.ai_complete(db, system, ask, json_mode=True, max_tokens=4096, task="creative",
                                           prefer_backup=bool(attempt))
        if not text:
            log.warning("content generate (%s) AI error: %s", kind, error)
            break
        try:
            data = content.normalize(kind, content.parse_json(text, kind), slides, template=tid)
            break
        except (ValueError, TypeError) as e:
            error = f"bad json: {e}"[:200]
            log.warning("content generate (%s) %s; answer starts: %r", kind, error, text[:300])
    if data is None:
        return JSONResponse({"error": "ai_failed", "detail": error or ""}, status_code=400)
    if kind == "carousel":
        for k, v in (("photo", photo), ("logo", logo)):
            if v:
                data["style"][k] = v
    params = {"goal": goal, "lang": lang, "slides": slides, "seconds": seconds, "product_id": pid or None}
    if tid:
        params["template"] = tid
    d = ContentDraft(account_id=acc.id, kind=kind, topic=topic, params_json=json.dumps(params),
                     data_json=json.dumps(data, ensure_ascii=False))
    db.add(d)
    db.commit()
    return _draft_json(d)


_cut_lock = threading.Lock()
_cut_session = None


@app.post("/api/content/cutout")
def content_cutout(body: dict = Body(...), user: User = Depends(current_user)):
    """Foydalanuvchi yuklagan rasmdan odamni fondan ajratadi (premium karusel uchun). rembg o'rnatilmagan bo'lsa — 503."""
    url = str(body.get("image") or "")
    name = url.rsplit("/uploads/", 1)[-1] if "/uploads/" in url else ""
    if not name or "/" in name or "\\" in name or not name.startswith(f"{user.id}-") or not (UPLOAD_DIR / name).is_file():
        err("bad_image")
    try:
        from PIL import Image
        from rembg import new_session, remove
    except ImportError:
        err("cutout_unavailable", 503)
    global _cut_session
    try:
        with _cut_lock:  # model katta — bir vaqtda bitta rasm
            if _cut_session is None:
                _cut_session = new_session("u2net_human_seg")
            im = Image.open(UPLOAD_DIR / name).convert("RGB")
            im.thumbnail((1600, 1600))
            out = remove(im, session=_cut_session, post_process_mask=True)
    except Exception as e:  # noqa: BLE001
        log.warning("cutout failed: %s", e)
        err("cutout_failed", 500)
    box = out.getbbox()
    if not box:
        err("cutout_failed", 500)
    new = f"{user.id}-{secrets.token_hex(10)}.png"
    out.crop(box).save(UPLOAD_DIR / new, optimize=True)
    return {"image": new, "image_url": f"{settings.APP_URL}/uploads/{new}"}


MAX_FRAMES, MAX_FRAME_B64 = 8, 450_000


def _frames(raw) -> list[str]:
    """Brauzer videodan olgan JPEG kadrlar (base64). Hajm va soni cheklangan."""
    out = []
    for f in raw if isinstance(raw, list) else []:
        f = str(f or "")
        if f.startswith("data:image/jpeg;base64,"):
            f = f.split(",", 1)[1]
        if 1000 < len(f) <= MAX_FRAME_B64 and re.fullmatch(r"[A-Za-z0-9+/=]+", f):
            out.append(f)
    return out[:MAX_FRAMES]


def _content_extra(db: Session, acc: IGAccount, kind: str, topic: str, goal: str, lang: str, body: dict):
    """Kontent reja, profil auditi va videoga baho."""
    token = decrypt(acc.access_token_enc)
    products = catalog.active_products(db, acc.id)
    business = (acc.ai_prompt or "").strip()[:2500]
    images: list[str] = []
    params: dict = {"goal": goal, "lang": lang}
    if kind == "plan":
        days = int(body.get("days") or 30)
        days = days if days in (7, 14, 30) else 30
        params["days"] = days
        try:
            captions = [" ".join((m.get("caption") or "").split())[:300]
                        for m in ig.list_media(token, limit=12) if m.get("caption")]
        except Exception:  # noqa: BLE001
            captions = []
        system = content.plan_prompt(lang, goal, days)
        prompt = content.user_prompt(topic, business, catalog.catalog_parts(products)[0], captions[:6], acc.username or "", "")
        max_tokens = 8000
    elif kind == "audit":
        try:
            profile, media = ig.get_profile(token), ig.list_media_stats(token, 25)
        except ig.IGError as e:
            log.warning("content audit: %s", e)
            err("ig_error")
        system = content.audit_prompt(lang)
        prompt = content.profile_text(profile, media) + "\n\nAbout the business:\n" + (business or "(not provided)")
        if topic:
            prompt += "\n\nOwner's question / focus:\n" + topic
        topic = topic or f"@{profile.get('username') or acc.username}"
        max_tokens = 4096
    else:
        images = _frames(body.get("frames"))
        if len(images) < 2:
            err("need_frames")
        params["frames"] = len(images)
        system = content.review_prompt(lang)
        prompt = (f"{len(images)} frames of the video are attached in order.\n\nOwner's notes / script / caption:\n"
                  + (topic or "(none)") + "\n\nAbout the business:\n" + (business[:1200] or "(not provided)"))
        max_tokens = 4096
    data, error = None, ""
    for attempt in range(2):
        ask = prompt if not attempt else prompt + "\n\nIMPORTANT: answer with ONE valid JSON object only, keep texts short."
        text, error = services.ai_complete(db, system, ask, json_mode=True, max_tokens=max_tokens, task="creative",
                                           prefer_backup=bool(attempt), images=images or None)
        if not text:
            log.warning("content %s AI error: %s", kind, error)
            break
        try:
            data = content.normalize(kind, content.parse_json(text, kind))
            break
        except (ValueError, TypeError) as e:
            error = f"bad json: {e}"[:200]
            log.warning("content %s %s; answer starts: %r", kind, error, text[:300])
    if data is None:
        return JSONResponse({"error": "ai_failed", "detail": error or ""}, status_code=400)
    d = ContentDraft(account_id=acc.id, kind=kind, topic=topic or kind, params_json=json.dumps(params),
                     data_json=json.dumps(data, ensure_ascii=False))
    db.add(d)
    db.commit()
    return _draft_json(d)


@app.put("/api/content/{draft_id}")
def content_update(draft_id: int, body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Foydalanuvchi matnni tahrirlagach saqlash (masalan, karusel slaydlari)."""
    d = _owned_draft(db, user, draft_id)
    data = body.get("data")
    if not isinstance(data, dict):
        err("bad_data")
    try:
        d.data_json = json.dumps(content.normalize(d.kind, data, 12), ensure_ascii=False)
    except (ValueError, TypeError):
        err("bad_data")
    db.commit()
    return _draft_json(d)


def _chat_used(db: Session, acc: IGAccount) -> int:
    """So'nggi 24 soatda ish maydonida yuborilgan chat xabarlari (foydalanuvchi tomonidan)."""
    return db.scalar(select(func.count(ContentMessage.id))
                     .join(ContentDraft, ContentDraft.id == ContentMessage.draft_id)
                     .join(IGAccount, IGAccount.id == ContentDraft.account_id)
                     .where(IGAccount.user_id == acc.user_id, ContentMessage.role == "user",
                            ContentMessage.created_at >= utcnow() - timedelta(days=1))) or 0


def _msg_json(m: ContentMessage) -> dict:
    try:
        extra = json.loads(m.text) if m.role == "assistant" and m.text.startswith("{") else None
    except ValueError:
        extra = None
    if isinstance(extra, dict):
        return {"id": m.id, "role": m.role, "text": extra.get("reply", ""), "action": extra.get("action"),
                "changed": bool(extra.get("changed")), "draft_id": extra.get("draft_id"), "created_at": iso(m.created_at)}
    return {"id": m.id, "role": m.role, "text": m.text, "action": None, "changed": False, "draft_id": None,
            "created_at": iso(m.created_at)}


def _chat_guard(db: Session, acc: IGAccount, d: ContentDraft | None, text: str) -> str:
    """Chat xarajatini cheklash: tarif, kunlik limit, xabar uzunligi, suhbat uzunligi va tezlik."""
    text = str(text or "").strip()
    if not text:
        err("empty")
    if len(text) > content.CHAT_MAX_CHARS:
        err("too_long")
    if not services.ai_available(db):
        err("ai_unavailable")
    limit = chat_limit(acc.user)
    if limit == 0:
        err("plan_locked", 403)
    if limit is not None and _chat_used(db, acc) >= limit:
        err("chat_limit", 429)
    if d is not None:
        users = db.scalars(select(ContentMessage).where(ContentMessage.draft_id == d.id, ContentMessage.role == "user")
                           .order_by(ContentMessage.id.desc())).all()
        if len(users) >= content.CHAT_THREAD_MAX:
            err("thread_full", 429)
        if users and (utcnow() - users[0].created_at).total_seconds() < content.CHAT_COOLDOWN:
            err("too_fast", 429)
    return text


def _chat_history(db: Session, d: ContentDraft) -> list[dict]:
    rows = db.scalars(select(ContentMessage).where(ContentMessage.draft_id == d.id)
                      .order_by(ContentMessage.id.desc()).limit(content.CHAT_HISTORY)).all()
    return [{"role": m.role, "content": _msg_json(m)["text"]} for m in reversed(rows)]


def _chat_messages(db: Session, d: ContentDraft) -> list[dict]:
    rows = db.scalars(select(ContentMessage).where(ContentMessage.draft_id == d.id).order_by(ContentMessage.id)).all()
    out = [_msg_json(m) for m in rows]
    ids = {m["draft_id"] for m in out if m["draft_id"]}
    drafts = {x.id: x for x in db.scalars(select(ContentDraft).where(ContentDraft.id.in_(ids)))} if ids else {}
    for m in out:  # chat ichidagi natija kartalari
        x = drafts.get(m["draft_id"]) if m["draft_id"] else None
        m["draft"] = _draft_json(x) if x and x.account_id == d.account_id else None
    return out


def _free_chat(db: Session, acc: IGAccount, history: list[dict], lang: str):
    products = catalog.active_products(db, acc.id)
    system = content.chat_prompt(lang, (acc.ai_prompt or "").strip()[:1500],
                                 catalog.catalog_parts(products)[0][:2500], acc.username or "")
    error = ""
    for attempt in range(2):
        out, error = services.ai_converse(db, system, history, json_mode=True, max_tokens=1200, task="chat",
                                          prefer_backup=bool(attempt))
        if not out:
            break
        try:
            reply, _, action = content.parse_chat(out)
            return reply, None, action, ""
        except (ValueError, TypeError) as e:
            error = f"bad json: {e}"[:200]
    return "", None, None, error


def _refine_draft(db: Session, d: ContentDraft, history: list[dict], lang: str):
    """Tayyor natijani chat orqali o'zgartirish. (reply, yangilangan data yoki None, xato). d.data_json yangilanadi."""
    try:
        old, params = json.loads(d.data_json or "{}"), json.loads(d.params_json or "{}")
    except ValueError:
        old, params = {}, {}
    cur = {k: v for k, v in old.items() if k != "style"} if d.kind == "carousel" else old
    system = content.refine_prompt(d.kind, params.get("lang") or lang) + "\n\nCurrent JSON:\n" + \
        json.dumps(cur, ensure_ascii=False)[:14000]
    max_tokens = 6000 if d.kind in ("plan", "carousel") else 4096
    error = ""
    for attempt in range(2):
        out, error = services.ai_converse(db, system, history, json_mode=True, max_tokens=max_tokens, task="creative",
                                          prefer_backup=bool(attempt))
        if not out:
            log.warning("content refine (%s) AI error: %s", d.kind, error)
            break
        try:
            reply, data, _ = content.parse_chat(out)
            if data is not None:
                n = len(data.get("slides") or [])
                n = 1 if n == 1 else max(3, min(10, n or int(params.get("slides") or 7)))
                new = content.normalize(d.kind, data, n, template=params.get("template", ""))
                if d.kind == "carousel":
                    new["style"] = old.get("style") or new.get("style")  # rasm, logo, shablon saqlanadi
                d.data_json = json.dumps(new, ensure_ascii=False)
                data = new
            return reply, data, ""
        except (ValueError, TypeError) as e:
            error = f"bad json: {e}"[:200]
            log.warning("content refine (%s) %s; answer starts: %r", d.kind, error, (out or "")[:300])
    return "", None, error


@app.get("/api/content/{draft_id}/chat")

def content_chat_get(draft_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = _owned_draft(db, user, draft_id)
    return {"messages": _chat_messages(db, d)}


@app.post("/api/content/chat")
def content_chat(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Erkin suhbat (yangi yoki davom) yoki tayyor natijani chat orqali tahrirlash (draft_id — natija)."""
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    did = int(body.get("draft_id") or 0)
    d = _owned_draft(db, user, did) if did else None
    if d is not None and d.account_id != acc.id:
        err("not_found", 404)
    text = _chat_guard(db, acc, d, body.get("text"))
    lang = str(body.get("lang") or user.lang)
    lang = lang if lang in LANGS else "ru"
    if d is None:  # yangi erkin suhbat
        d = ContentDraft(account_id=acc.id, kind="chat", topic=text[:200],
                         params_json=json.dumps({"lang": lang}), data_json=json.dumps({"title": text[:80]}, ensure_ascii=False))
        db.add(d)
        db.flush()
    history = _chat_history(db, d) + [{"role": "user", "content": text}]
    if d.kind == "chat":
        reply, data, action, error = _free_chat(db, acc, history, lang)
    else:
        reply, data, error = _refine_draft(db, d, history, lang)
        action = None
    if not reply and data is None:
        db.rollback()
        return JSONResponse({"error": "ai_failed", "detail": error or ""}, status_code=400)
    db.add(ContentMessage(draft_id=d.id, role="user", text=text))
    db.add(ContentMessage(draft_id=d.id, role="assistant",
                          text=json.dumps({"reply": reply, "action": action, "changed": data is not None and d.kind != "chat"},
                                          ensure_ascii=False)))
    db.commit()
    return {"draft": _draft_json(d), "messages": _chat_messages(db, d), "chat_used": _chat_used(db, acc),
            "chat_limit": chat_limit(acc.user)}


def _last_result(db: Session, thread: ContentDraft) -> ContentDraft | None:
    """Suhbatdagi oxirgi natija (tahrir uchun)."""
    for m in db.scalars(select(ContentMessage).where(ContentMessage.draft_id == thread.id, ContentMessage.role == "assistant")
                        .order_by(ContentMessage.id.desc()).limit(12)):
        did = _msg_json(m).get("draft_id")
        if did:
            x = db.get(ContentDraft, int(did))
            if x and x.account_id == thread.account_id:
                return x
    return None


@app.post("/api/content/ask")
def content_ask(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """ChatGPT uslubidagi yagona kirish: AI xabarni tahlil qiladi, kerak bo'lsa vositani o'zi tanlab natija yaratadi
    (natija chatda karta bo'lib chiqadi), aks holda oddiy javob beradi yoki oxirgi natijani tahrirlaydi."""
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    tid = int(body.get("thread_id") or 0)
    thread = _owned_draft(db, user, tid) if tid else None
    if thread is not None and (thread.account_id != acc.id or thread.kind != "chat"):
        err("not_found", 404)
    text = _chat_guard(db, acc, thread, body.get("text"))
    lang = str(body.get("lang") or user.lang)
    lang = lang if lang in LANGS else "ru"
    template = content.template_id(body.get("template"))
    frames = _frames(body.get("frames"))
    photo, logo = content._img(body.get("photo")), content._img(body.get("logo"))
    if thread is None:
        thread = ContentDraft(account_id=acc.id, kind="chat", topic=text[:200], params_json=json.dumps({"lang": lang}),
                              data_json=json.dumps({"title": text[:80]}, ensure_ascii=False))
        db.add(thread)
        db.flush()
    last = _last_result(db, thread)
    attached = ", ".join(x for x in (f"carousel template {template}" if template else "",
                                       f"a video ({len(frames)} frames)" if frames else "",
                                       "a photo" if photo else "") if x)
    history = _chat_history(db, thread) + [{"role": "user", "content": text}]
    products = catalog.active_products(db, acc.id)
    system = content.route_prompt(lang, (acc.ai_prompt or "").strip()[:1500], catalog.catalog_parts(products)[0][:2500],
                                  acc.username or "", f"{last.kind}: {_draft_json(last)['title']}" if last else "", attached)
    route, error = None, ""
    for attempt in range(2):
        out, error = services.ai_converse(db, system, history, json_mode=True, max_tokens=1200, task="chat",
                                          prefer_backup=bool(attempt))
        if not out:
            log.warning("content ask route AI error: %s", error)
            break
        try:
            route = content.parse_route(out)
            break
        except (ValueError, TypeError) as e:
            error = f"bad json: {e}"[:200]
    if route is None:
        db.rollback()
        return JSONResponse({"error": "ai_failed", "detail": error or ""}, status_code=400)
    intent = route["intent"]
    if frames:
        intent = "review"
    elif template and intent != "edit":
        intent = "carousel"
    if intent == "edit" and last is None:
        intent = "chat"
    reply, draft_id, changed = route["reply"], None, False
    if intent == "review" and not frames:
        intent, reply = "chat", content.NEED_VIDEO.get(lang, content.NEED_VIDEO["ru"])
    if intent == "chat" and not reply:
        reply = "…"
    if intent == "edit":
        r_reply, data, error = _refine_draft(db, last, history, route["lang"] or lang)
        if not r_reply and data is None:
            db.rollback()
            return JSONResponse({"error": "ai_failed", "detail": error or ""}, status_code=400)
        reply, draft_id, changed = r_reply or reply, last.id, data is not None
    elif intent != "chat":
        gen = {"account_id": acc.id, "kind": intent, "topic": route["topic"] or text, "goal": route["goal"],
               "lang": route["lang"] or lang, "slides": route["slides"], "seconds": route["seconds"], "days": route["days"]}
        if intent == "carousel":
            tpl = template or content.DEFAULT_TEMPLATE.get(route["goal"], "sales-neon")
            if tpl.startswith("face-") and not photo:
                tpl = content.DEFAULT_TEMPLATE.get(route["goal"], "sales-neon")
            gen.update(template=tpl, photo=photo, logo=logo)
        elif intent == "audit":
            gen["topic"] = route["topic"]
        elif intent == "review":
            gen.update(frames=frames, topic=text)
        res = content_generate(body=gen, user=user, db=db)
        if isinstance(res, JSONResponse):
            db.rollback()
            return res
        draft_id = res["id"]
        d = db.get(ContentDraft, draft_id)
        params = json.loads(d.params_json or "{}")
        params["thread_id"] = thread.id
        d.params_json = json.dumps(params)
    db.add(ContentMessage(draft_id=thread.id, role="user", text=text))
    db.add(ContentMessage(draft_id=thread.id, role="assistant",
                          text=json.dumps({"reply": reply, "draft_id": draft_id, "changed": changed, "intent": intent},
                                          ensure_ascii=False)))
    db.commit()
    return {"thread": _draft_json(thread), "messages": _chat_messages(db, thread), "chat_used": _chat_used(db, acc),
            "chat_limit": chat_limit(acc.user), "used_today": _content_used(db, acc)}


@app.delete("/api/content/{draft_id}")

def content_delete(draft_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = _owned_draft(db, user, draft_id)
    db.execute(ContentMessage.__table__.delete().where(ContentMessage.draft_id == d.id))
    db.delete(d)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- CRM

@app.get("/api/crm")
def crm_board(account_id: int, q: str = "", assigned: str = "", user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    stages = crm.get_stages(acc)
    ids = [s["id"] for s in stages]
    stmt = select(Contact).where(Contact.account_id == acc.id, Contact.stage.in_(ids))
    if q.strip():
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(Contact.username).like(like), func.lower(Contact.name).like(like),
                              func.lower(Contact.fields_json).like(like)))
    if assigned == "me":
        stmt = stmt.where(Contact.assigned_to == user.id)
    elif assigned == "none":
        stmt = stmt.where(Contact.assigned_to.is_(None))
    elif assigned.isdigit():
        stmt = stmt.where(Contact.assigned_to == int(assigned))
    cards = db.scalars(stmt.order_by(Contact.stage_changed_at.desc()).limit(1000)).all()
    reminders = dict(db.execute(select(Note.contact_id, func.min(Note.remind_at)).where(
        Note.account_id == acc.id, Note.remind_at.is_not(None), Note.reminded.is_(False)).group_by(Note.contact_id)).all())
    notes = dict(db.execute(select(Note.contact_id, func.count(Note.id)).where(
        Note.account_id == acc.id, Note.kind == "note").group_by(Note.contact_id)).all())
    totals = {sid: {"count": 0, "sum": 0} for sid in ids}
    for c in cards:
        totals[c.stage]["count"] += 1
        totals[c.stage]["sum"] += c.deal_value or 0
    return {"stages": stages, "totals": totals,
            "cards": [{**contact_json(c), "notes": notes.get(c.id, 0), "next_reminder": iso(reminders.get(c.id))}
                      for c in cards],
            "team": _team_options(db, user)}


STALE_DAYS = 3
LEAD_LIKE = (Contact.fields_json.like('%"phone"%'), Contact.fields_json.like('%"email"%'))


def _phone_key(v: str) -> str:
    d = re.sub(r"\D", "", v or "")
    return d[-9:] if len(d) >= 7 else ""


def _crm_lists(acc: IGAccount, stmt):
    """Ro'yxat filtrlari: lidlar, e'tibor kerak, unutilganlar."""
    stages = crm.get_stages(acc)
    open_ids = [s["id"] for s in stages if s["type"] == "open"]
    stale = utcnow() - timedelta(days=STALE_DAYS)
    return {
        "leads": stmt.where(or_(*LEAD_LIKE)),
        "attention": stmt.where(Contact.unread > 0),
        "forgotten": stmt.where(Contact.stage.in_(open_ids),
                                func.coalesce(Contact.last_message_at, Contact.last_seen_at) < stale),
    }


def _count(db: Session, stmt) -> int:
    return db.scalar(select(func.count()).select_from(stmt.subquery())) or 0


def _tasks_stmt(acc: IGAccount, user: User):
    stmt = select(Note).where(Note.account_id == acc.id, Note.remind_at.is_not(None))
    if user.is_manager:
        stmt = stmt.where(or_(Note.created_by == user.id, Note.contact_id.in_(
            select(Contact.id).where(Contact.assigned_to == user.id))))
    return stmt


def _duplicate_groups(db: Session, acc: IGAccount) -> list[list[Contact]]:
    groups: dict[str, list[Contact]] = {}
    for c in db.scalars(select(Contact).where(Contact.account_id == acc.id, Contact.fields_json.like('%"phone"%'))):
        k = _phone_key(c.fields.get("phone", ""))
        if k:
            groups.setdefault(k, []).append(c)
    return [g for g in groups.values() if len(g) > 1]


@app.get("/api/crm/summary")
def crm_summary(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    base = select(Contact.id).where(Contact.account_id == acc.id)
    lists = _crm_lists(acc, base)
    end_today = datetime.combine(utcnow().date() + timedelta(days=1), datetime.min.time())
    tasks = _tasks_stmt(acc, user).where(Note.done.is_(False))
    tags: set[str] = set()
    for (tj,) in db.execute(select(Contact.tags_json).where(Contact.account_id == acc.id, Contact.tags_json != "[]")):
        try:
            tags.update(json.loads(tj or "[]"))
        except ValueError:
            pass
    stages = crm.get_stages(acc)
    return {"clients": _count(db, base), "leads": _count(db, lists["leads"]), "attention": _count(db, lists["attention"]),
            "forgotten": _count(db, lists["forgotten"]),
            "deals": _count(db, base.where(Contact.stage.in_([s["id"] for s in stages]))),
            "tasks": _count(db, tasks), "urgent": _count(db, tasks.where(Note.remind_at < end_today)),
            "overdue": _count(db, tasks.where(Note.remind_at < utcnow())),
            "tags": len(tags), "duplicates": len(_duplicate_groups(db, acc)),
            "ai_collect_leads": acc.ai_collect_leads, "ai_enabled": acc.ai_enabled}


@app.get("/api/crm/clients")
def crm_clients(account_id: int, q: str = "", period: str = "all", list: str = "", stage: str = "",
                assigned: str = "", tag: str = "", flow: int = 0, page: int = 1,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    stmt = _contacts_query(db, acc, q.strip().lstrip("@"), tag.strip(), flow)
    now = utcnow()
    since = {"today": datetime.combine(now.date(), datetime.min.time()), "week": now - timedelta(days=7),
             "month": now - timedelta(days=30)}.get(period)
    if since:
        stmt = stmt.where(Contact.created_at >= since)
    stages = crm.get_stages(acc)
    won_ids = [s["id"] for s in stages if s["type"] == "won"]
    funnel = {"total": _count(db, stmt), "leads": _count(db, stmt.where(or_(*LEAD_LIKE))),
              "clients": _count(db, stmt.where(Contact.stage.in_(won_ids))),
              "manual": _count(db, stmt.where(Contact.igsid.like("manual:%")))}
    if list in ("leads", "attention", "forgotten"):
        stmt = _crm_lists(acc, stmt)[list]
    if stage == "none":
        stmt = stmt.where(Contact.stage.is_(None))
    elif stage:
        stmt = stmt.where(Contact.stage == stage)
    if assigned == "me":
        stmt = stmt.where(Contact.assigned_to == user.id)
    elif assigned == "none":
        stmt = stmt.where(Contact.assigned_to.is_(None))
    elif assigned.isdigit():
        stmt = stmt.where(Contact.assigned_to == int(assigned))
    total = _count(db, stmt)
    per = 30
    rows = db.scalars(stmt.order_by(func.coalesce(Contact.last_message_at, Contact.last_seen_at).desc(), Contact.id.desc())
                      .offset((max(page, 1) - 1) * per).limit(per)).all()
    ids = [c.id for c in rows]
    msgs = dict(db.execute(select(Message.contact_id, func.count(Message.id)).where(Message.contact_id.in_(ids))
                           .group_by(Message.contact_id)).all()) if ids else {}
    tags: set[str] = set()
    for (tj,) in db.execute(select(Contact.tags_json).where(Contact.account_id == acc.id, Contact.tags_json != "[]")):
        try:
            tags.update(json.loads(tj or "[]"))
        except ValueError:
            pass
    return {"items": [{**contact_json(c), "messages": msgs.get(c.id, 0)} for c in rows], "total": total, "per_page": per,
            "funnel": funnel, "stages": stages, "team": _team_options(db, user), "tags": sorted(tags),
            "ai_collect_leads": acc.ai_collect_leads, "ai_enabled": acc.ai_enabled}


@app.post("/api/contacts")
def contact_create(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    name = str(body.get("name") or "").strip()[:255]
    phone = str(body.get("phone") or "").strip()[:40]
    if not name and not phone:
        err("empty")
    c = Contact(account_id=acc.id, igsid=f"manual:{secrets.token_hex(8)}", name=name,
                username=str(body.get("username") or "").strip().lstrip("@")[:120])
    if phone:
        c.fields = {"phone": phone}
    db.add(c)
    db.commit()
    stage = body.get("stage") or crm.get_stages(acc)[0]["id"]
    if crm.stage_by_id(acc, stage):
        crm.set_stage(db, c, stage, user.name or user.email)
    if body.get("deal_value"):
        try:
            c.deal_value = max(0, min(int(body["deal_value"]), 10**12))
            db.commit()
        except (TypeError, ValueError):
            pass
    return contact_json(c)


@app.get("/api/crm/tasks")
def crm_tasks(account_id: int, done: int = 0, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    stmt = _tasks_stmt(acc, user).where(Note.done.is_(bool(done)))
    rows = db.scalars(stmt.order_by(Note.remind_at.desc() if done else Note.remind_at).limit(300)).all()
    contacts = {c.id: c for c in db.scalars(select(Contact).where(Contact.id.in_({n.contact_id for n in rows})))} if rows else {}
    out = []
    for n in rows:
        c = contacts.get(n.contact_id)
        out.append({"id": n.id, "text": n.text, "remind_at": iso(n.remind_at), "done": n.done, "author": n.author,
                    "contact_id": n.contact_id, "contact": (f"@{c.username}" if c and c.username else (c.name if c else "")) or "—",
                    "phone": c.fields.get("phone", "") if c else ""})
    return {"items": out}


def _owned_note(db: Session, user: User, note_id: int) -> Note:
    n = db.get(Note, note_id)
    if not n:
        err("not_found", 404)
    _owned_contact(db, user, n.contact_id)
    return n


@app.patch("/api/notes/{note_id}")
def note_update(note_id: int, body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = _owned_note(db, user, note_id)
    if "done" in body:
        n.done = bool(body["done"])
        if n.done:
            n.reminded = True
    if "text" in body and n.kind == "note":
        n.text = str(body["text"] or "")[:4000]
    db.commit()
    return {"ok": True, "done": n.done}


@app.delete("/api/notes/{note_id}")
def note_delete(note_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = _owned_note(db, user, note_id)
    if n.kind != "note":
        err("forbidden", 403)
    db.delete(n)
    db.commit()
    return {"ok": True}


@app.get("/api/crm/tags")
def crm_tags(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    counts: dict[str, int] = {}
    for (tj,) in db.execute(select(Contact.tags_json).where(Contact.account_id == acc.id, Contact.tags_json != "[]")):
        try:
            for tg in set(json.loads(tj or "[]")):
                counts[tg] = counts.get(tg, 0) + 1
        except ValueError:
            pass
    return {"items": [{"tag": k, "count": v} for k, v in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]}


@app.post("/api/crm/tags")
def crm_tags_edit(body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Tegni qayta nomlash ({from, to}) yoki o'chirish ({from}, to bo'sh)."""
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    old = str(body.get("from") or "").strip()
    new = str(body.get("to") or "").strip()[:60]
    if not old:
        err("empty")
    n = 0
    for c in db.scalars(select(Contact).where(Contact.account_id == acc.id,
                                              Contact.tags_json.like(f'%{json.dumps(old, ensure_ascii=False)}%'))):
        if old in c.tags:
            tags = [t for t in c.tags if t != old]
            if new and new not in tags:
                tags.append(new)
            c.tags = tags
            n += 1
    db.commit()
    return {"changed": n}


@app.get("/api/crm/duplicates")
def crm_duplicates(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    return {"groups": [{"phone": g[0].fields.get("phone", ""), "items": [contact_json(c) for c in g]}
                       for g in _duplicate_groups(db, acc)]}


@app.get("/api/crm/report")
def crm_report(account_id: int, days: int = 30, user: User = Depends(current_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, account_id)
    days = days if days in (7, 30, 90) else 30
    since = utcnow() - timedelta(days=days)
    stages = crm.get_stages(acc)
    won_ids = [s["id"] for s in stages if s["type"] == "won"]
    lost_ids = [s["id"] for s in stages if s["type"] == "lost"]
    new = db.scalars(select(Contact).where(Contact.account_id == acc.id, Contact.created_at >= since)).all()
    won = db.scalars(select(Contact).where(Contact.account_id == acc.id, Contact.stage.in_(won_ids),
                                           Contact.stage_changed_at >= since)).all()
    lost = _count(db, select(Contact.id).where(Contact.account_id == acc.id, Contact.stage.in_(lost_ids),
                                                Contact.stage_changed_at >= since))
    per_new: dict[str, int] = {}
    per_won: dict[str, int] = {}
    for c in new:
        per_new[c.created_at.date().isoformat()] = per_new.get(c.created_at.date().isoformat(), 0) + 1
    for c in won:
        k = c.stage_changed_at.date().isoformat()
        per_won[k] = per_won.get(k, 0) + 1
    leads = sum(1 for c in new if "phone" in c.fields or "email" in c.fields)
    by_stage = []
    for s in stages:
        cnt, total = db.execute(select(func.count(Contact.id), func.coalesce(func.sum(Contact.deal_value), 0)).where(
            Contact.account_id == acc.id, Contact.stage == s["id"])).one()
        by_stage.append({**s, "count": cnt or 0, "sum": int(total or 0)})
    owner = user.workspace
    people = []
    for m in [owner, *crm.team_members(db, owner.id)]:
        assigned = _count(db, select(Contact.id).where(Contact.account_id == acc.id, Contact.assigned_to == m.id,
                                                        Contact.stage.is_not(None)))
        mw = [c for c in won if c.assigned_to == m.id]
        people.append({"id": m.id, "name": m.name or m.email, "role": "owner" if m.id == owner.id else ("ai" if m.is_ai else "manager"),
                       "assigned": assigned, "won": len(mw), "revenue": sum(c.deal_value or 0 for c in mw)})
    return {"days": days, "new": len(new), "leads": leads, "won": len(won), "lost": lost,
            "revenue": sum(c.deal_value or 0 for c in won),
            "conversion": round(len(won) * 100 / len(new)) if new else 0,
            "series": {"new": [{"date": d, "value": per_new.get(d, 0)} for d in _days(days)],
                       "won": [{"date": d, "value": per_won.get(d, 0)} for d in _days(days)]},
            "stages": by_stage, "people": people}


@app.get("/api/crm/stages")
def crm_stages(account_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"stages": crm.get_stages(owned_account(db, user, account_id))}


@app.put("/api/crm/stages")
def crm_stages_save(body: dict = Body(...), user: User = Depends(owner_user), db: Session = Depends(get_db)):
    acc = owned_account(db, user, int(body.get("account_id") or 0))
    stages = crm.validate_stages(body.get("stages"))
    if isinstance(stages, str):
        err(stages)
    ids = {s["id"] for s in stages}
    # O'chirilgan bosqichdagi mijozlar birinchi bosqichga o'tadi
    for c in db.scalars(select(Contact).where(Contact.account_id == acc.id, Contact.stage.is_not(None))):
        if c.stage not in ids:
            c.stage = stages[0]["id"]
    acc.crm_stages_json = json.dumps(stages, ensure_ascii=False)
    db.commit()
    return {"stages": stages}


@app.get("/api/contacts/{contact_id}/timeline")
def contact_timeline(contact_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _owned_contact(db, user, contact_id)
    notes = db.scalars(select(Note).where(Note.contact_id == c.id).order_by(Note.id.desc()).limit(100)).all()
    msgs = db.scalars(select(Message).where(Message.contact_id == c.id).order_by(Message.id.desc()).limit(50)).all()
    items = [{"type": n.kind, "id": f"n{n.id}", "text": n.text, "author": n.author, "created_at": iso(n.created_at),
              "remind_at": iso(n.remind_at), "reminded": n.reminded} for n in notes]
    items += [{"type": "message", "id": f"m{m.id}", "text": m.text, "direction": m.direction, "source": m.source,
               "created_at": iso(m.created_at)} for m in msgs]
    items.sort(key=lambda x: x["created_at"] or "", reverse=True)
    return {"contact": contact_json(c), "stages": crm.get_stages(c.account), "items": items[:120],
            "team": _team_options(db, user)}


@app.post("/api/contacts/{contact_id}/notes")
def contact_note(contact_id: int, body: dict = Body(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _owned_contact(db, user, contact_id)
    text = str(body.get("text") or "").strip()
    if not text:
        err("empty")
    note = crm.add_note(db, c, text, user.name or user.email, created_by=user.id)
    if body.get("remind_at"):
        try:
            when = datetime.fromisoformat(str(body["remind_at"]).replace("Z", "+00:00"))
        except ValueError:
            err("bad_date")
        if when.tzinfo:
            when = when.astimezone(timezone.utc).replace(tzinfo=None)
        note.remind_at = when
        db.commit()
    return contact_timeline(contact_id, user, db)


# ---------------------------------------------------------------- admin: platforma sozlamalari, parol

@app.post("/api/admin/users/{user_id}/password")
def admin_set_password(user_id: int, body: dict = Body(...), admin: User = Depends(admin_user),
                       db: Session = Depends(get_db)):
    u = _get_user(db, user_id)
    password = str(body.get("password") or "")
    if len(password) < 8:
        err("password_short")
    u.password_hash = hash_password(password)
    db.commit()
    return {"ok": True}


PLAIN_SETTINGS = ("smtp_host", "smtp_port", "smtp_user", "smtp_from", "google_client_id", "ai_provider", "gemini_model",
                  "claude_model", "claude_model_creative", "ai_alert_tjs", "usd_tjs")


def _platform_settings(db: Session) -> dict:
    out = {"telegram_username": get_setting(db, "telegram_username")}
    for k in PLAIN_SETTINGS:
        out[k] = get_setting(db, k)
    for k in services.SECRET_KEYS:
        out[f"{k}_set"] = bool(get_setting(db, k))
    out["google_redirect"] = _google_redirect()
    out["ai_provider"] = services.ai_provider(db)
    out["gemini_model"] = out["gemini_model"] or services.GEMINI_DEFAULT_MODEL
    out["claude_model"] = services.claude_model(db, "chat")
    out["claude_model_creative"] = services.claude_model(db, "creative")
    out["claude_models"] = [{"id": k, "input": v[0], "output": v[1]} for k, v in services.CLAUDE_MODELS.items()]
    out["ai_alert_tjs"], out["usd_tjs"] = services.spend_alert_config(db)
    return out


@app.get("/api/admin/platform")
def admin_platform(admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    return _platform_settings(db)


@app.put("/api/admin/platform")
def admin_platform_save(body: dict = Body(...), admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    if "ai_provider" in body and body["ai_provider"] not in services.AI_PROVIDERS:
        err("bad_provider")
    for k in ("claude_model", "claude_model_creative"):
        if k in body and body[k] not in services.CLAUDE_MODELS:
            err("bad_model")
    for k in PLAIN_SETTINGS:
        if k in body:
            set_setting(db, k, str(body[k] or "").strip()[:255])
    for k in services.SECRET_KEYS:
        if body.get(k):  # bo'sh qoldirilsa — eski qiymat saqlanadi
            services.set_secret(db, k, str(body[k]).strip())
        if body.get(f"clear_{k}"):
            services.set_secret(db, k, "")
    return _platform_settings(db)


@app.get("/api/admin/ai-usage")
def admin_ai_usage(days: int = 30, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """AI xarajati: model va vazifa bo'yicha; 1000 ta so'rovning o'rtacha narxi."""
    days = max(1, min(days, 365))
    since = utcnow() - timedelta(days=days)
    rows = db.execute(select(AiUsage.provider, AiUsage.model, AiUsage.task, func.count(AiUsage.id),
                             func.sum(AiUsage.input_tokens), func.sum(AiUsage.output_tokens), func.sum(AiUsage.cost_micro))
                      .where(AiUsage.created_at >= since)
                      .group_by(AiUsage.provider, AiUsage.model, AiUsage.task)).all()
    items = []
    for provider, model, task, n, inp, out, cost in rows:
        n, inp, out, cost = n or 0, inp or 0, out or 0, (cost or 0) / 1_000_000
        items.append({"provider": provider, "model": model, "task": task, "requests": n, "input_tokens": inp,
                      "output_tokens": out, "cost_usd": round(cost, 4),
                      "avg_input": round(inp / n) if n else 0, "avg_output": round(out / n) if n else 0,
                      "per_1000_usd": round(cost / n * 1000, 3) if n else 0})
    items.sort(key=lambda x: -x["requests"])
    alert, rate = services.spend_alert_config(db)
    month = services.month_claude_usd(db)
    return {"days": days, "items": items, "total_usd": round(sum(x["cost_usd"] for x in items), 4),
            "month_usd": round(month, 4), "month_tjs": round(month * rate, 2), "alert_tjs": alert, "usd_tjs": rate}


@app.post("/api/admin/platform/test-ai")
def admin_test_ai(admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    answer, error = services.ai_generate(db, "A flower shop in Dushanbe. Delivery is free.",
                                         [{"role": "user", "content": "Salom! Yetkazib berish bepulmi?"}])
    if not answer:
        return JSONResponse({"error": "ai_failed", "detail": error or ""}, status_code=400)
    return {"answer": answer, "provider": services.ai_provider(db)}


@app.post("/api/admin/platform/test-email")
def admin_test_email(body: dict = Body(...), admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    cfg = services.smtp_config(db)
    if not cfg:
        err("email_disabled")
    try:
        services.send_email(cfg, str(body.get("to") or admin.email), "ChatFlow SMTP test", "SMTP ishlayapti ✅")
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": "smtp_failed", "detail": str(e)[:300]}, status_code=400)
    return {"ok": True}


# ---------------------------------------------------------------- API kalitlar va MCP server (Claude, ChatGPT, Cursor)

MAX_TOKENS = 10


def _token_json(t: ApiToken) -> dict:
    return {"id": t.id, "name": t.name, "prefix": t.prefix, "scope": t.scope,
            "created_at": iso(t.created_at), "last_used_at": iso(t.last_used_at)}


@app.get("/api/tokens")
def tokens_list(user: User = Depends(owner_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.id.desc())).all()
    return {"items": [_token_json(t) for t in rows], "mcp_url": f"{settings.APP_URL.rstrip('/')}/mcp"}


@app.post("/api/tokens")
def tokens_create(body: dict = Body(...), user: User = Depends(owner_user), db: Session = Depends(get_db)):
    if (db.scalar(select(func.count(ApiToken.id)).where(ApiToken.user_id == user.id)) or 0) >= MAX_TOKENS:
        err("too_many_tokens")
    raw, prefix, digest = mcp.new_token()
    t = ApiToken(user_id=user.id, name=(str(body.get("name") or "").strip() or "MCP")[:80], prefix=prefix,
                 token_hash=digest, scope="write" if body.get("scope") == "write" else "read")
    db.add(t)
    db.commit()
    return {**_token_json(t), "token": raw}  # kalit faqat shu javobda ko'rinadi


@app.delete("/api/tokens/{token_id}")
def tokens_delete(token_id: int, user: User = Depends(owner_user), db: Session = Depends(get_db)):
    t = db.get(ApiToken, token_id)
    if not t or t.user_id != user.id:
        err("not_found", 404)
    db.delete(t)
    db.commit()
    return {"ok": True}


def _mcp_auth(db: Session, header: str) -> tuple[ApiToken | None, User | None]:
    raw = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not raw.startswith(mcp.TOKEN_PREFIX):
        return None, None
    t = db.scalar(select(ApiToken).where(ApiToken.token_hash == mcp.hash_token(raw)))
    u = db.get(User, t.user_id) if t else None
    if not t or not u or u.is_blocked or u.is_manager:
        return None, None
    now = utcnow()
    if not t.last_used_at or now - t.last_used_at > timedelta(minutes=1):
        t.last_used_at = now
        db.commit()
    return t, u


MCP_ERRORS = {
    "not_found": "Not found (or it belongs to another workspace).", "window_closed":
    "Instagram 24-hour window is closed: the customer has not written in the last 24 hours, so a message cannot be sent.",
    "plan_inactive": "The ChatFlow plan has expired — renew it in ChatFlow to use automation.",
    "bad_stage": "Unknown CRM stage. Call get_crm_stages for valid ids.", "empty": "Text is empty.",
    "message_text": "Message must be 1–1000 characters.", "ai_unavailable": "AI is not configured on this ChatFlow server.",
    "bad_date": "Bad date: use ISO-8601, e.g. 2026-11-20T09:00:00Z.",
}


def _mcp_process(header: str, body) -> tuple[int, dict | list | None]:
    from .db import SessionLocal
    with SessionLocal() as db:
        token, user = _mcp_auth(db, header)
        if not token:
            return 401, {"error": "invalid_token"}
        if not mcp.rate_ok(token.id):
            return 429, {"error": "rate_limited"}

        def call(t: mcp.Tool, args: dict):
            if not is_active(user.workspace):
                raise mcp.ToolError(MCP_ERRORS["plan_inactive"])
            try:
                return t.fn(db=db, user=user, **args)
            except HTTPException as e:
                code = str(e.detail)
                raise mcp.ToolError(MCP_ERRORS.get(code) or (code[3:] if code.startswith("ig:") else code))
            except (TypeError, ValueError) as e:
                raise mcp.ToolError(f"Bad arguments: {e}")

        if isinstance(body, list):
            out = [r for r in (mcp.handle(m, token.scope, call) for m in body) if r is not None]
            return (200, out) if out else (202, None)
        res = mcp.handle(body, token.scope, call)
        return (200, res) if res is not None else (202, None)


@app.api_route("/mcp", methods=["GET", "POST", "DELETE"], include_in_schema=False)
async def mcp_endpoint(request: Request):
    if request.method != "POST":  # holatsiz server: SSE oqim va sessiyalar yo'q
        return PlainTextResponse("Method Not Allowed", status_code=405, headers={"Allow": "POST"})
    try:
        body = json.loads(await request.body() or b"null")
    except ValueError:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
    status, data = await asyncio.to_thread(_mcp_process, request.headers.get("authorization", ""), body)
    if status == 401:
        return JSONResponse({"error": "invalid_token", "error_description": "Create an API key in ChatFlow → Settings → API & MCP"},
                            status_code=401, headers={"WWW-Authenticate": 'Bearer realm="ChatFlow"'})
    if status == 202:
        return PlainTextResponse("", status_code=202)
    return JSONResponse(data, status_code=status)


# ---------- MCP asboblari (mavjud endpoint funksiyalari ustida yupqa qatlam)

def _mcp_acc(db: Session, user: User, account_id) -> IGAccount:
    if account_id:
        return owned_account(db, user, int(account_id))
    accs = user.workspace.accounts
    if not accs:
        raise mcp.ToolError("No Instagram account is connected to ChatFlow yet.")
    return accs[0]


def _mcp_contact(c: Contact, stages: dict[str, str]) -> dict:
    f = c.fields
    return {"id": c.id, "username": c.username and f"@{c.username}", "name": c.name, "phone": f.get("phone", ""),
            "email": f.get("email", ""), "stage": c.stage, "stage_name": stages.get(c.stage or "", ""),
            "deal_value": c.deal_value or 0, "tags": c.tags, "last_message": c.last_message_preview,
            "last_message_at": iso(c.last_message_at), "unread": c.unread or 0, "can_message": c.can_message(),
            "assigned_to": (c.assignee.name or c.assignee.email) if c.assignee else None,
            "created_at": iso(c.created_at)}


def _stage_names(acc: IGAccount) -> dict[str, str]:
    return {s["id"]: s.get("name", s["id"]) for s in crm.get_stages(acc)}


ACC_PROP = {"account_id": {"type": "integer", "description": "Instagram account id from list_accounts (optional)."}}


@mcp.tool("list_accounts", "Instagram accounts", "List Instagram accounts connected to this ChatFlow workspace.")
def mcp_list_accounts(db: Session, user: User):
    return {"accounts": [{**account_json(a), "ai_seller": a.ai_enabled, "telegram": bool(a.tg_chat_id)}
                         for a in user.workspace.accounts],
            "plan": plan_json(user.workspace)}


@mcp.tool("get_overview", "Overview & KPIs",
          "Key numbers for an account: messages in/out (24h vs previous 24h), new contacts and leads (7d vs previous 7d), "
          "what needs attention (unread, overdue tasks, closing 24h windows), CRM summary and reply sources.",
          ACC_PROP)
def mcp_overview(db: Session, user: User, account_id=None):
    acc = _mcp_acc(db, user, account_id)
    home = home_overview(acc.id, user, db)
    home.pop("recent", None)
    s = crm_summary(acc.id, user, db)
    return {"account": f"@{acc.username}", **home, "totals": stats(acc.id, user, db),
            "crm": {k: s[k] for k in ("clients", "leads", "attention", "forgotten", "deals", "tasks", "overdue")}}


@mcp.tool("get_daily_stats", "Daily statistics",
          "Day-by-day series for the last N days (7–90): automated messages sent, new contacts, button clicks, plus top flows.",
          {**ACC_PROP, "days": {"type": "integer", "minimum": 7, "maximum": 90, "default": 30}})
def mcp_daily(db: Session, user: User, account_id=None, days: int = 30):
    acc = _mcp_acc(db, user, account_id)
    return stats_series(acc.id, int(days), user, db)


@mcp.tool("list_contacts", "Find contacts & leads",
          "Search customers (CRM). Filters: query (username/name/phone), list=leads|attention|forgotten, stage id "
          "(or 'none'), period=today|week|month|all. 30 per page.",
          {**ACC_PROP, "query": {"type": "string"}, "list": {"type": "string", "enum": ["leads", "attention", "forgotten"]},
           "stage": {"type": "string"}, "period": {"type": "string", "enum": ["today", "week", "month", "all"]},
           "page": {"type": "integer", "minimum": 1, "default": 1}})
def mcp_contacts(db: Session, user: User, account_id=None, query: str = "", list: str = "", stage: str = "",  # noqa: A002
                 period: str = "all", page: int = 1):
    acc = _mcp_acc(db, user, account_id)
    r = crm_clients(acc.id, q=query, period=period, list=list, stage=stage, assigned="", tag="", flow=0,
                    page=int(page), user=user, db=db)
    names = _stage_names(acc)
    rows = db.scalars(select(Contact).where(Contact.id.in_([i["id"] for i in r["items"]]))).all()
    by_id = {c.id: c for c in rows}
    return {"total": r["total"], "page": int(page), "per_page": r["per_page"], "funnel": r["funnel"],
            "contacts": [_mcp_contact(by_id[i["id"]], names) for i in r["items"] if i["id"] in by_id]}


@mcp.tool("get_conversation", "Read a conversation",
          "Latest Direct messages with one contact (oldest first), plus the contact card. Does not mark them as read.",
          {"contact_id": {"type": "integer"}, "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50}},
          ["contact_id"])
def mcp_conversation(db: Session, user: User, contact_id: int, limit: int = 50):
    c = _owned_contact(db, user, int(contact_id))
    msgs = db.scalars(select(Message).where(Message.contact_id == c.id)
                      .order_by(Message.created_at.desc(), Message.id.desc()).limit(max(1, min(int(limit), 200)))).all()
    return {"contact": _mcp_contact(c, _stage_names(c.account)), "window_left_h": _conv_json(c)["window_left_h"],
            "bot_paused": c.bot_paused(),
            "messages": [{"from": "customer" if m.direction == "in" else m.source, "text": m.text, "at": iso(m.created_at)}
                         for m in reversed(msgs)]}


@mcp.tool("get_crm_stages", "CRM stages", "CRM pipeline stages (id, name, type open/won/lost) with deal counts and sums.",
          ACC_PROP)
def mcp_stages(db: Session, user: User, account_id=None):
    acc = _mcp_acc(db, user, account_id)
    b = crm_board(acc.id, q="", assigned="", user=user, db=db)
    return {"stages": [{**s, **b["totals"].get(s["id"], {})} for s in b["stages"]]}


@mcp.tool("list_tasks", "CRM tasks & reminders", "Open (or done) CRM reminders, soonest first.",
          {**ACC_PROP, "done": {"type": "boolean", "default": False}})
def mcp_tasks(db: Session, user: User, account_id=None, done: bool = False):
    acc = _mcp_acc(db, user, account_id)
    return crm_tasks(acc.id, 1 if done else 0, user, db)


@mcp.tool("list_flows", "Automation flows",
          "Automation flows (comment / Direct / story triggers) with trigger keywords, active state, runs and conversion.",
          ACC_PROP)
def mcp_flows(db: Session, user: User, account_id=None):
    acc = _mcp_acc(db, user, account_id)
    keep = ("id", "name", "active", "runs", "trigger", "users", "converted", "conversion", "last_run", "updated_at")
    return {"flows": [{k: f[k] for k in keep} for f in flows_list(acc.id, user, db)["items"]]}


@mcp.tool("create_flow", "Create a flow with AI",
          "Generate a new automation flow from a plain-language description (e.g. 'when someone comments SALE, reply "
          "publicly and DM them a 10% promo code'). It is created INACTIVE — review it, then use set_flow_active.",
          {**ACC_PROP, "description": {"type": "string", "minLength": 5, "maxLength": 2000}}, ["description"], write=True)
def mcp_create_flow(db: Session, user: User, description: str, account_id=None):
    acc = _mcp_acc(db, user, account_id)
    r = flow_generate({"account_id": acc.id, "prompt": description}, user, db)
    if isinstance(r, JSONResponse):
        raise mcp.ToolError("AI could not build the flow — try describing it differently.")
    return {"flow": {k: r[k] for k in ("id", "name", "active", "trigger", "nodes")}, "problems": r["errors"],
            "editor_url": f"{settings.APP_URL.rstrip('/')}/app/flows/{r['id']}"}


@mcp.tool("set_flow_active", "Turn a flow on/off", "Activate or deactivate a flow. A flow with errors cannot be activated.",
          {"flow_id": {"type": "integer"}, "active": {"type": "boolean"}}, ["flow_id", "active"], write=True)
def mcp_flow_active(db: Session, user: User, flow_id: int, active: bool):
    r = flow_save(int(flow_id), {"active": bool(active)}, user, db)
    if active and not r["active"]:
        raise mcp.ToolError(f"The flow has problems and was not activated: {r['errors']}")
    return {"id": r["id"], "name": r["name"], "active": r["active"]}


@mcp.tool("update_contact", "Update a contact",
          "Move a contact to a CRM stage (stage id or name; 'none' removes it from the pipeline), set deal value, "
          "rename, add or remove tags.",
          {"contact_id": {"type": "integer"}, "stage": {"type": "string"}, "deal_value": {"type": "integer", "minimum": 0},
           "name": {"type": "string"}, "add_tags": {"type": "array", "items": {"type": "string"}},
           "remove_tags": {"type": "array", "items": {"type": "string"}}}, ["contact_id"], write=True)
def mcp_update_contact(db: Session, user: User, contact_id: int, stage: str | None = None, deal_value: int | None = None,
                       name: str | None = None, add_tags: list | None = None, remove_tags: list | None = None):
    c = _owned_contact(db, user, int(contact_id))
    body: dict = {}
    if stage is not None:
        if stage.strip().lower() in ("", "none"):
            body["stage"] = None
        else:
            want = stage.strip().lower()
            match = next((s for s in crm.get_stages(c.account)
                          if s["id"].lower() == want or str(s.get("name", "")).strip().lower() == want), None)
            if not match:
                raise mcp.ToolError(MCP_ERRORS["bad_stage"])
            body["stage"] = match["id"]
    if deal_value is not None:
        body["deal_value"] = deal_value
    if name is not None:
        body["name"] = name
    if add_tags or remove_tags:
        tags = [t for t in c.tags if t not in set(remove_tags or [])]
        tags += [str(t).strip()[:40] for t in add_tags or [] if str(t).strip() and str(t).strip() not in tags]
        body["tags"] = tags
    if not body:
        raise mcp.ToolError("Nothing to change.")
    contact_update(c.id, body, user, db)
    db.refresh(c)
    return {"contact": _mcp_contact(c, _stage_names(c.account))}


@mcp.tool("add_note", "Add a CRM note / reminder",
          "Add a note to a contact. With remind_at (ISO-8601 UTC) it becomes a task; the reminder arrives in Telegram.",
          {"contact_id": {"type": "integer"}, "text": {"type": "string", "minLength": 1, "maxLength": 2000},
           "remind_at": {"type": "string", "description": "ISO-8601, e.g. 2026-11-20T09:00:00Z"}},
          ["contact_id", "text"], write=True)
def mcp_add_note(db: Session, user: User, contact_id: int, text: str, remind_at: str = ""):
    body = {"text": text, **({"remind_at": remind_at} if remind_at else {})}
    contact_note(int(contact_id), body, user, db)
    return {"ok": True, "contact_id": int(contact_id), "remind_at": remind_at or None}


@mcp.tool("send_message", "Send a Direct message",
          "Send a Direct message to one contact on Instagram as a human agent (the bot pauses for 60 min). Only possible "
          "within 24 hours of the customer's last message. Always confirm the exact text with the user first.",
          {"contact_id": {"type": "integer"}, "text": {"type": "string", "minLength": 1, "maxLength": 1000}},
          ["contact_id", "text"], write=True, destructive=True)
def mcp_send(db: Session, user: User, contact_id: int, text: str):
    inbox_send(int(contact_id), {"text": text, "pause": True}, user, db)
    c = _owned_contact(db, user, int(contact_id))
    return {"ok": True, "to": c.username and f"@{c.username}" or c.name, "text": text}


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"ok": True}


# ---------------------------------------------------------------- React ilova (SPA)

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

if (WEB_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith(("api/", "webhook", "auth/google", "tg/", "uploads/", "mcp")):
        return JSONResponse({"error": "not_found"}, status_code=404)
    static = (WEB_DIR / path).resolve()
    if path and static.is_file() and WEB_DIR.resolve() in static.parents:
        return FileResponse(static)
    index = WEB_DIR / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return PlainTextResponse("Frontend build topilmadi (app/web).", status_code=503)
