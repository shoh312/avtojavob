"""Ssenariy dvigateli: webhook hodisasi -> trigger -> bloklar zanjiri.

Instagram qoidalari (kodda hisobga olingan):
  * Izohga javoban faqat 1 ta "private reply" yuborish mumkin. Mijoz tugma bosmaguncha yoki
    yozmaguncha unga yana xabar yuborib bo'lmaydi.
  * Mijoz oxirgi marta yozgan/bosgandan keyin 24 soat ichida xabar yuborish mumkin.
"""

import hashlib
import logging
import random
import re
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import instagram as ig
from .config import settings
from .db import SessionLocal
from .flows import field_key, trigger_of
from .models import (SEND_KINDS, Broadcast, Contact, EventLog, Flow, FlowSession, IGAccount, Message, NodeStat,
                     ProcessedEvent, ScheduledJob, utcnow)
from . import aimanager, cargo, catalog, channels, crm, services, tgbot
from .plans import account_owner_active
from .security import decrypt, encrypt

log = logging.getLogger("engine")

_APOSTROPHES = re.compile(r"[‘’ʻʼ`´]")
FLOW_PREFIX = "F:"
MAX_STEPS = 25
SESSION_TTL = timedelta(hours=24)


# ---------------------------------------------------------------- yordamchilar

def normalize(text: str) -> str:
    text = _APOSTROPHES.sub("'", text or "").lower()
    return " ".join(text.split())


def keyword_match(data: dict, text: str) -> bool:
    match = data.get("match") or "contains"
    if match == "any":
        return True
    t = normalize(text)
    keywords = [normalize(k) for k in (data.get("keywords") or "").split(",") if k.strip()]
    if match == "exact":
        return t in keywords
    return any(k and k in t for k in keywords)


def mark_processed(db: Session, key: str) -> bool:
    """True — yangi hodisa; False — avval ishlangan."""
    if len(key) > 64:  # Instagram mid'lari ~200 belgi
        prefix, _, rest = key.partition(":")
        key = f"{prefix}:#{hashlib.sha256(rest.encode()).hexdigest()}"
    db.add(ProcessedEvent(key=key))
    try:
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False
    except Exception:
        db.rollback()
        raise


def sends_last_hour(db: Session, account_id: int) -> int:
    since = utcnow() - timedelta(hours=1)
    return db.scalar(select(func.count(EventLog.id)).where(
        EventLog.account_id == account_id, EventLog.kind.in_(SEND_KINDS), EventLog.created_at >= since)) or 0


def bump(db: Session, flow_id: int, node_id: str, key: str) -> None:
    stat = db.scalar(select(NodeStat).where(NodeStat.flow_id == flow_id, NodeStat.node_id == node_id,
                                            NodeStat.key == key))
    if stat:
        stat.count += 1
    else:
        db.add(NodeStat(flow_id=flow_id, node_id=node_id, key=key, count=1))
    try:
        db.commit()
    except IntegrityError:  # parallel yozuv — keyingi safar sanaladi
        db.rollback()


def get_contact(db: Session, account: IGAccount, igsid: str, username: str = "") -> Contact:
    contact = db.scalar(select(Contact).where(Contact.account_id == account.id, Contact.igsid == igsid))
    if not contact:
        contact = Contact(account_id=account.id, igsid=igsid, username=username[:120])
        db.add(contact)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            contact = db.scalar(select(Contact).where(Contact.account_id == account.id, Contact.igsid == igsid))
    if username and contact.username != username:
        contact.username = username[:120]
    contact.last_seen_at = utcnow()
    db.commit()
    return contact


def touch_inbound(db: Session, contact: Contact) -> None:
    contact.last_inbound_at = utcnow()
    contact.last_seen_at = utcnow()
    db.commit()


def mid_key(mid: str) -> str:
    return hashlib.sha1(mid.encode()).hexdigest() if mid else ""


def contact_lang(db: Session, contact: Contact) -> str | None:
    """Mijoz yozayotgan til kodi (uz/ru/tj/en) — oxirgi kiruvchi xabarlar bo'yicha."""
    rows = db.scalars(select(Message.text).where(Message.contact_id == contact.id, Message.direction == "in")
                      .order_by(Message.id.desc()).limit(10)).all()
    lang = services.conversation_lang(list(reversed(rows)))
    return services.LANG_CODES.get(lang) if lang else None


def _out_twin(existing: list, text: str, when, window: int = 180):
    """ChatFlow yozib qo'ygan chiquvchi xabar (echo/tarix takrori). -> (xabar, media_mi) yoki (None, False)."""
    media = not text or text.startswith("[")
    for m in existing:
        if m.direction != "out" or m.source == "app":
            continue
        if abs((m.created_at - when).total_seconds()) > window:
            continue
        if media:
            return m, True  # kartochka/rasm — matnli javob bilan birga yuborilgan
        if m.ext_id:
            continue
        a, b = (m.text or "").strip()[:60], text.strip()[:60]
        if a and b and (a.startswith(b) or b.startswith(a)):
            return m, False
    return None, False


def record_message(db: Session, account_id: int, contact: Contact, direction: str, text: str, source: str,
                   mid: str = "") -> None:
    """Jonli chat tarixi."""
    text = (text or "").strip()
    db.add(Message(account_id=account_id, contact_id=contact.id, direction=direction, source=source, text=text[:2000],
                   ext_id=mid_key(mid)))
    contact.last_message_at = utcnow()
    contact.last_message_preview = text[:250]
    if direction == "in":
        contact.unread = (contact.unread or 0) + 1
    db.commit()


def log_event(db: Session, account: IGAccount, contact: Contact | None, kind: str, incoming: str = "",
              detail: str = "", flow_id: int | None = None) -> None:
    db.add(EventLog(account_id=account.id, flow_id=flow_id, contact_id=contact.id if contact else None, kind=kind,
                    username=contact.username if contact else "", incoming=incoming[:1000], detail=detail[:1000]))
    db.commit()


def contact_card(contact: Contact, title: str, extra: str = "") -> str:
    lines = [title, ""]
    who = " ".join(x for x in (f"@{contact.username}" if contact.username else "", contact.name) if x)
    lines.append(f"👤 {who or contact.igsid}")
    for k, v in contact.fields.items():
        lines.append(f"• {k}: {v}")
    if contact.tags:
        lines.append("🏷 " + ", ".join(contact.tags))
    if extra:
        lines += ["", extra]
    return "\n".join(lines)


_PHONE = re.compile(r"(?<![\w+])\+?\d[\d\s\-().]{6,18}\d(?!\w)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def extract_contact_info(text: str) -> dict:
    found = {}
    m = _EMAIL.search(text or "")
    if m:
        found["email"] = m.group(0)[:200]
    for m in _PHONE.finditer(_EMAIL.sub(" ", text or "")):
        if crm.plausible_phone(m.group(0)):
            found["phone"] = m.group(0).strip()[:40]
            break
    return found


def capture_lead(db: Session, account: IGAccount, contact: Contact, text: str) -> bool:
    """Direct'dagi telefon/email: kontaktga saqlash, CRM'ga qo'shish, Telegram'ga xabar."""
    found = {k: v for k, v in extract_contact_info(text).items() if contact.fields.get(k) != v}
    if found.get("phone") and cargo.is_track(db, account, found["phone"]):
        found.pop("phone")  # kargo trek raqami — telefon emas
    if not found:
        return False
    fields = contact.fields
    fields.update(found)
    contact.fields = fields
    db.commit()
    log_event(db, account, contact, "answer", text, ", ".join(f"{k} = {v}" for k, v in found.items()))
    if found.get("phone"):
        cargo.link_by_phone(db, account, contact)
    if not contact.stage:
        crm.set_stage(db, contact, crm.get_stages(account)[0]["id"], "⚡ Direct")
    if account.tg_notify_leads and account.tg_chat_id:
        notify_telegram(db, account, contact_card(contact, "🎯 Lead · Direct"), contact)
    return True


def notify_telegram(db: Session, account: IGAccount, text: str, contact: Contact | None = None,
                    user_id: int | None = None) -> None:
    tgbot.notify(db, account, text, contact, user_id)


def fill(template: str, contact: Contact) -> str:
    values = {"username": f"@{contact.username}" if contact.username else "", "name": contact.name or ""}
    values.update({k: str(v) for k, v in contact.fields.items()})
    return re.sub(r"\{([a-z_][a-z0-9_]*)\}", lambda m: values.get(m.group(1), ""), template or "").strip()


# ---------------------------------------------------------------- graf

class Graph:
    def __init__(self, data: dict):
        self.nodes = {n["id"]: n for n in data.get("nodes", []) if n.get("id")}
        self.edges = data.get("edges", [])

    def next(self, node_id: str, handle: str = "out") -> str | None:
        for e in self.edges:
            if e.get("source") == node_id and (e.get("sourceHandle") or "out") == handle:
                return e.get("target")
        return None


@dataclass
class Ctx:
    db: Session
    account: IGAccount
    contact: Contact
    flow: Flow
    graph: Graph
    token: str
    comment_id: str | None = None   # private reply uchun (bir marta)
    private_used: bool = False
    incoming: str = ""
    sent: list = field(default_factory=list)

    def log(self, kind: str, detail: str = "") -> None:
        self.db.add(EventLog(account_id=self.account.id, flow_id=self.flow.id, contact_id=self.contact.id,
                             kind=kind, username=self.contact.username, incoming=self.incoming[:1000],
                             detail=detail[:1000]))
        self.db.commit()


def make_ctx(db: Session, account: IGAccount, contact: Contact, flow: Flow, **kw) -> Ctx:
    return Ctx(db=db, account=account, contact=contact, flow=flow, graph=Graph(flow.graph),
               token=decrypt(account.access_token_enc), **kw)


def describe(text: str, buttons: list[dict]) -> str:
    return text + ("  " + " ".join(f"[{b['title']}]" for b in buttons) if buttons else "")


def send(ctx: Ctx, message: dict, desc: str) -> bool:
    if sends_last_hour(ctx.db, ctx.account.id) >= settings.HOURLY_SEND_LIMIT:
        ctx.log("skipped", "limit")
        return False
    try:
        if ctx.comment_id and not ctx.private_used:
            ig.private_reply(ctx.token, ctx.comment_id, message)
            ctx.private_used = True
            ctx.log("private_reply", desc)
        elif ctx.contact.can_message():
            channels.send(ctx.db, ctx.account, ctx.contact, message)
            ctx.log("dm_reply", desc)
        else:
            # Instagram ruxsat bermaydi: mijoz javob bermaguncha kutish kerak
            ctx.log("skipped", "wait_user")
            return False
    except ig.IGError as e:
        ctx.log("error", f"{desc[:200]} → {e}")
        return False
    ctx.sent.append(message)
    record_message(ctx.db, ctx.account.id, ctx.contact, "out", desc, "flow")
    return True


# ---------------------------------------------------------------- bloklar

def build_message(ctx: Ctx, node: dict) -> tuple[dict, str]:
    d = node.get("data") or {}
    text = fill(d.get("text", ""), ctx.contact)
    buttons = []
    for b in (d.get("buttons") or [])[:3]:
        title = (b.get("title") or "").strip()[:20]
        if not title:
            continue
        if b.get("kind") == "url":
            buttons.append(ig.url_button(title, b.get("url") or ""))
        else:
            buttons.append(ig.postback_button(title, f"{FLOW_PREFIX}{ctx.flow.id}:{node['id']}:{b.get('id')}"))
    return ig.build_message(text, buttons), describe(text, buttons)


def check_follows(ctx: Ctx) -> bool:
    if channels.is_tg(ctx.contact):
        return True  # Telegram'da Instagram obunasini tekshirib bo'lmaydi
    try:
        profile = ig.get_user_profile(ctx.token, ctx.contact.igsid)
    except ig.IGError as e:
        ctx.log("error", f"follow_check → {e}")
        return True  # tekshirib bo'lmasa — mijozni to'xtatmaymiz
    if profile.get("username") and not ctx.contact.username:
        ctx.contact.username = profile["username"][:120]
    ctx.contact.follows = bool(profile.get("is_user_follow_business"))
    ctx.db.commit()
    return ctx.contact.follows


def check_tg_member(ctx: Ctx, chat: str) -> bool:
    if not channels.is_tg(ctx.contact):
        return True  # Instagram mijozini Telegram kanalida tekshirib bo'lmaydi
    try:
        return channels.is_member(ctx.account, ctx.contact, chat)
    except Exception as e:  # noqa: BLE001 — bot kanalda admin emas va hokazo
        ctx.log("error", f"tg_member {chat} → {e}"[:300])
        return True


def evaluate(ctx: Ctx, d: dict) -> bool:
    check = d.get("check")
    if check == "follows":
        return check_follows(ctx)
    if check == "tg_member":
        from .flows import norm_tg_chat
        return check_tg_member(ctx, norm_tg_chat(d.get("tg_chat") or ""))
    if check == "has_tag":
        return (d.get("tag") or "").strip() in ctx.contact.tags
    if check == "has_field":
        return bool(ctx.contact.fields.get((d.get("field") or "").strip().lower()))
    return False


def webhook_payload(account, flow, c, d: dict, test: bool = False) -> dict:
    """Webhook'ga yuboriladigan JSON: kontakt + ssenariy + blokdagi qo'shimcha maydonlar."""
    fields = c.fields if c is not None else {"phone": "+992 90 123 45 67"}
    extra = {}
    for row in d.get("extra") or []:
        key = str((row or {}).get("key") or "").strip()
        if key:
            extra[key[:40]] = fill(str(row.get("value") or ""), c)[:500] if c is not None else str(row.get("value") or "")
    return {
        "event": "flow_webhook", "test": test, "sent_at": utcnow().replace(microsecond=0).isoformat() + "Z",
        "flow": {"id": flow.id, "name": flow.name}, "account": account.username,
        "contact": {
            "id": c.id if c is not None else 0,
            "igsid": c.igsid if c is not None else "1234567890",
            "username": c.username if c is not None else "test_user",
            "name": c.name if c is not None else "Test User",
            "phone": fields.get("phone", ""), "email": fields.get("email", ""),
            "stage": (c.stage or "") if c is not None else "",
            "tags": c.tags if c is not None else ["lead"], "fields": fields,
        },
        "data": extra,
    }


def apply_action(ctx: Ctx, d: dict) -> None:
    c = ctx.contact
    op = d.get("op")
    if op == "add_tag":
        c.tags = c.tags + [d.get("tag", "")]
    elif op == "remove_tag":
        c.tags = [t for t in c.tags if t != (d.get("tag") or "").strip()]
    elif op == "set_field":
        fields = c.fields
        fields[(d.get("field") or "").strip().lower()] = fill(d.get("value", ""), c)[:500]
        c.fields = fields
    elif op == "notify":
        if ctx.account.tg_chat_id:
            notify_telegram(ctx.db, ctx.account, contact_card(c, f"🔔 {fill(d.get('text', ''), c) or ctx.flow.name}"), c)
        else:
            ctx.log("error", "notify → telegram_not_connected")
    elif op == "set_stage":
        if not crm.set_stage(ctx.db, c, (d.get("stage") or "").strip(), f"⚡ {ctx.flow.name}") and \
                not crm.stage_by_id(ctx.account, d.get("stage")):
            ctx.log("error", "set_stage → unknown_stage")
    elif op == "webhook":
        problem = services.post_webhook((d.get("url") or "").strip(), webhook_payload(ctx.account, ctx.flow, c, d))
        ctx.log("error" if problem else "webhook", f"webhook → {problem}" if problem else d.get("url", ""))
    ctx.db.commit()


def run_from(ctx: Ctx, node_id: str | None) -> None:
    db, g = ctx.db, ctx.graph
    for _ in range(MAX_STEPS):
        if not node_id:
            return
        node = g.nodes.get(node_id)
        if not node:
            return
        ntype, d = node.get("type"), node.get("data") or {}

        if ntype == "trigger":
            node_id = g.next(node_id)
        elif ntype == "message":
            message, desc = build_message(ctx, node)
            if not send(ctx, message, desc):
                return
            bump(db, ctx.flow.id, node_id, "sent")
            if any(b.get("kind") != "url" for b in d.get("buttons") or []):
                return  # tugmali xabar: ssenariy tugma bosilganda davom etadi
            node_id = g.next(node_id)
        elif ntype == "question":
            if not send(ctx, ig.build_message(fill(d.get("text", ""), ctx.contact)), fill(d.get("text", ""), ctx.contact)):
                return
            bump(db, ctx.flow.id, node_id, "sent")
            for s in db.scalars(select(FlowSession).where(FlowSession.contact_id == ctx.contact.id)):
                db.delete(s)
            db.flush()
            db.add(FlowSession(contact_id=ctx.contact.id, flow_id=ctx.flow.id, node_id=node_id,
                               expires_at=utcnow() + SESSION_TTL))
            db.commit()
            return
        elif ntype == "condition":
            ok = evaluate(ctx, d)
            bump(db, ctx.flow.id, node_id, "yes" if ok else "no")
            node_id = g.next(node_id, "yes" if ok else "no")
        elif ntype == "action":
            apply_action(ctx, d)
            bump(db, ctx.flow.id, node_id, "done")
            node_id = g.next(node_id)
        elif ntype == "webhook":
            url = (d.get("url") or "").strip()
            res = services.send_webhook(url, webhook_payload(ctx.account, ctx.flow, ctx.contact, d))
            bump(db, ctx.flow.id, node_id, "sent" if res["ok"] else "failed")
            ctx.log("webhook" if res["ok"] else "error", url if res["ok"] else f"webhook → {res['error']}")
            fail = g.next(node_id, "fail")
            node_id = g.next(node_id) if res["ok"] or not fail else fail
        elif ntype == "delay":
            target = g.next(node_id)
            if target:
                minutes = int(d.get("amount") or 1) * (60 if d.get("unit") == "hours" else 1)
                db.add(ScheduledJob(contact_id=ctx.contact.id, flow_id=ctx.flow.id, node_id=target,
                                    run_at=utcnow() + timedelta(minutes=minutes)))
                db.commit()
                bump(db, ctx.flow.id, node_id, "scheduled")
            return
        else:
            return
    ctx.log("error", "loop_limit")


# ---------------------------------------------------------------- triggerlar

def find_flow(db: Session, account: IGAccount, kind: str, text: str, media_id: str | None = None,
              channel: str = "ig"):
    flows = db.scalars(select(Flow).where(Flow.account_id == account.id, Flow.active.is_(True),
                                          Flow.trigger_kind == kind, Flow.channel.in_((channel, "all")))
                       .order_by(Flow.id)).all()
    candidates = []
    for f in flows:
        trig = trigger_of(f.graph)
        if not trig:
            continue
        d = trig.get("data") or {}
        if d.get("media_id") and d.get("media_id") != media_id:
            continue
        if kind == "story_mention" or keyword_match(d, text):
            candidates.append((not d.get("media_id"), d.get("match") == "any", f.id, f, trig))
    if not candidates:
        return None, None
    candidates.sort(key=lambda c: c[:3])  # aniq post > kalit so'z > "har qanday"
    return candidates[0][3], candidates[0][4]


def start_flow(ctx: Ctx, trig: dict) -> None:
    ctx.flow.runs += 1
    ctx.db.commit()
    bump(ctx.db, ctx.flow.id, trig["id"], "runs")
    run_from(ctx, ctx.graph.next(trig["id"]))


def handle_comment(db: Session, account: IGAccount, value: dict) -> None:
    sender = value.get("from") or {}
    sender_id = str(sender.get("id") or "")
    if not sender_id or sender_id == account.ig_user_id:
        return  # o'zimizning izoh/javobimiz
    comment_id = value.get("id")
    if not comment_id:
        return
    text = value.get("text") or ""
    media_id = (value.get("media") or {}).get("id")

    flow, trig = find_flow(db, account, "comment", text, media_id)
    if not flow or not mark_processed(db, f"c:{comment_id}"):
        return
    contact = get_contact(db, account, sender_id, sender.get("username") or "")
    record_message(db, account.id, contact, "in", f"💬 {text}", "comment")
    if contact.bot_paused():
        return
    ctx = make_ctx(db, account, contact, flow, comment_id=comment_id, incoming=text)

    variants = [v.strip() for v in (trig["data"].get("comment_replies") or "").splitlines() if v.strip()]
    if variants:
        reply = fill(random.choice(variants), contact)
        try:
            ig.reply_to_comment(ctx.token, comment_id, reply)
            ctx.log("comment_reply", reply)
        except ig.IGError as e:
            ctx.log("error", f"comment_reply → {e}")
    start_flow(ctx, trig)


def handle_answer(db: Session, account: IGAccount, contact: Contact, session: FlowSession, text: str) -> None:
    flow = db.get(Flow, session.flow_id)
    if not flow or not flow.active:
        db.delete(session)
        db.commit()
        return
    ctx = make_ctx(db, account, contact, flow, incoming=text)
    node = ctx.graph.nodes.get(session.node_id)
    if not node:
        db.delete(session)
        db.commit()
        return
    d = node.get("data") or {}
    value = text.strip()
    validator = d.get("validate") or "any"
    valid = {
        "any": bool(value),
        "phone": 7 <= len(re.sub(r"\D", "", value)) <= 15 and bool(re.fullmatch(r"[\d\s()+\-.]+", value)),
        "email": bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value)),
        "number": bool(re.fullmatch(r"-?\d+([.,]\d+)?", value)),
    }.get(validator, bool(value))

    if not valid:
        session.attempts += 1
        db.commit()
        if session.attempts >= 3:
            db.delete(session)
            db.commit()
            ctx.log("skipped", "answer_attempts")
            return
        err = fill(d.get("error_text") or "", contact)
        if err:
            send(ctx, ig.build_message(err), err)
        return

    key = field_key(d)
    fields = contact.fields
    fields[key] = value[:500]
    contact.fields = fields
    if key == "name" and not contact.name:
        contact.name = value[:255]
    db.delete(session)
    db.commit()
    bump(db, flow.id, node["id"], "answered")
    ctx.log("answer", f"{key} = {value[:100]}")
    # Telefon yoki email qoldirgan mijoz — avtomatik CRM'ning birinchi bosqichiga
    if key in ("phone", "email") and not contact.stage:
        crm.set_stage(db, contact, crm.get_stages(account)[0]["id"], f"⚡ {flow.name}")
    if account.tg_notify_leads and account.tg_chat_id:
        notify_telegram(db, account, contact_card(contact, f"🎯 {flow.name}"), contact)
    run_from(ctx, ctx.graph.next(node["id"]))


def handle_postback(db: Session, account: IGAccount, contact: Contact, payload: str, title: str, mid: str) -> None:
    if payload.startswith(catalog.ORDER_PREFIX):
        pid = payload[len(catalog.ORDER_PREFIX):]
        if pid.isdigit() and mark_processed(db, f"p:{mid}"):
            handle_order(db, account, contact, int(pid))
        return
    if not payload.startswith(FLOW_PREFIX):
        log.info("postback: begona payload %r", payload[:40])
        return
    try:
        flow_id_s, node_id, btn_id = payload[len(FLOW_PREFIX):].split(":", 2)
        flow_id = int(flow_id_s)
    except ValueError:
        return
    flow = db.get(Flow, flow_id)
    if not flow or flow.account_id != account.id or not flow.active:
        log.info("postback: ssenariy #%s topilmadi yoki o'chirilgan", flow_id)
        return
    if not mark_processed(db, f"p:{mid}"):
        return
    # Tugma bosilsa — kutilayotgan savol bekor qilinadi
    for s in db.scalars(select(FlowSession).where(FlowSession.contact_id == contact.id)):
        db.delete(s)
    db.commit()
    ctx = make_ctx(db, account, contact, flow, incoming=f"[{title or 'button'}]")
    bump(db, flow.id, node_id, f"clicked:{btn_id}")
    ctx.log("click", title or "")
    run_from(ctx, ctx.graph.next(node_id, f"btn:{btn_id}"))


AVATAR_TTL = timedelta(days=7)


def save_contact_avatar(contact: Contact, url: str | None) -> None:
    """Profil rasmini uploads/ ga saqlaydi (Instagram havolalari bir necha kunda eskiradi)."""
    import secrets as _secrets
    from pathlib import Path
    contact.avatar_at = utcnow()
    data = ig.fetch_image(url) if url else None
    if not data:
        return
    ext = ".png" if data.startswith(b"\x89PNG") else ".webp" if data[8:12] == b"WEBP" else ".jpg"
    folder = Path(settings.UPLOAD_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"c{contact.id}-{_secrets.token_hex(6)}{ext}"
    (folder / name).write_bytes(data)
    old = contact.avatar
    contact.avatar = name
    if old and old != name:
        (folder / old).unlink(missing_ok=True)


def apply_profile(contact: Contact, profile: dict) -> None:
    contact.username = (profile.get("username") or contact.username or "")[:120]
    if profile.get("name") and not contact.name:
        contact.name = str(profile["name"])[:120]
    if profile.get("is_user_follow_business") is not None:
        contact.follows = bool(profile.get("is_user_follow_business"))
    save_contact_avatar(contact, profile.get("profile_pic"))


def ensure_profile(db: Session, account: IGAccount, contact: Contact) -> None:
    if contact.profile_checked:
        return
    contact.profile_checked = True
    try:
        if channels.is_tg(contact):
            apply_profile(contact, channels.profile(account, contact))
        else:
            apply_profile(contact, ig.get_user_profile(decrypt(account.access_token_enc), contact.igsid))
    except Exception as e:  # noqa: BLE001
        log.info("profile @%s: %s", contact.igsid, e)
    db.commit()


_avatar_runs: dict[int, float] = {}


def refresh_avatars(account_id: int, limit: int = 12) -> int:
    """Chatlar ochilganda: rasmi yo'q yoki eskirgan kontaktlarning profilini yangilash (fonda, oz-ozdan)."""
    import time as _time
    now_s = _time.monotonic()
    if now_s - _avatar_runs.get(account_id, 0) < 60:
        return 0
    _avatar_runs[account_id] = now_s
    done = 0
    with SessionLocal() as db:
        account = db.get(IGAccount, account_id)
        if not account or not account.active:
            return 0
        token = decrypt(account.access_token_enc)
        stale = utcnow() - AVATAR_TTL
        rows = db.scalars(select(Contact).where(
            Contact.account_id == account_id, Contact.last_message_at.is_not(None), ~Contact.igsid.like("manual:%"),
            ~Contact.igsid.like("tg:%"),
            (Contact.avatar_at.is_(None)) | (Contact.avatar_at < stale))
            .order_by(Contact.last_message_at.desc()).limit(limit)).all()
        for c in rows:
            try:
                apply_profile(c, ig.get_user_profile(token, c.igsid))
                done += 1
            except Exception as e:  # noqa: BLE001
                c.avatar_at = utcnow()  # xato bo'lsa ham keyinroq qayta urinamiz
                log.info("avatar @%s: %s", c.igsid, e)
            db.commit()
    return done


ECHO_WAIT_SECONDS = 2.0
AGENT_PAUSE_MINUTES = 60


def echo_media_label(message: dict) -> str:
    kinds = [a.get("type") for a in message.get("attachments") or []]
    if not kinds:
        return ""
    return {"image": "[📷]", "video": "[🎬]", "audio": "[🎤]", "file": "[📎]"}.get(kinds[0] or "", "[media]")


def handle_echo(db: Session, account: IGAccount, event: dict) -> None:
    """Biznes akkauntdan yuborilgan xabar. ChatFlow yubormagan bo'lsa — egasi Instagram ilovasidan yozgan."""
    import time
    message = event.get("message") or {}
    mid = message.get("mid") or ""
    recipient = str((event.get("recipient") or {}).get("id") or "")
    if not mid or not recipient or recipient == account.ig_user_id:
        return
    if ig.sent_by_us(mid):
        return
    time.sleep(ECHO_WAIT_SECONDS)  # API javobi webhook'dan keyin kelishi mumkin
    if ig.sent_by_us(mid) or not mark_processed(db, f"echo:{mid}"):
        return
    contact = get_contact(db, account, recipient)
    if db.scalar(select(Message.id).where(Message.contact_id == contact.id, Message.ext_id == mid_key(mid))):
        return
    text = message.get("text") or echo_media_label(message) or "[media]"
    recent = db.scalars(select(Message).where(Message.contact_id == contact.id, Message.direction == "out",
                                              Message.created_at >= utcnow() - timedelta(minutes=5))).all()
    twin, media = _out_twin(recent, text if message.get("text") else "[media]", utcnow(), 240)
    if twin:
        if not media:
            twin.ext_id = mid_key(mid)
            db.commit()
        return  # buni ChatFlow o'zi yuborgan
    record_message(db, account.id, contact, "out", text, "app", mid)
    contact.unread = 0  # egasi javob berdi — o'qilgan
    until = utcnow() + timedelta(minutes=AGENT_PAUSE_MINUTES)
    if not contact.bot_paused_until or contact.bot_paused_until < until:
        contact.bot_paused_until = until  # odam suhbatga kirdi — bot jim turadi
    db.commit()


def sync_history(db: Session, account: IGAccount, contact: Contact) -> int:
    """Instagram'dagi suhbat tarixini (ikkala tomon) chatga qo'shadi. Qo'shilganlar sonini qaytaradi."""
    if contact.igsid.startswith("manual:"):
        return 0
    if channels.is_tg(contact):  # Telegram tarixini bot o'qiy olmaydi — faqat ChatFlow ko'rgan xabarlar
        contact.history_synced = True
        db.commit()
        return 0
    try:
        items = ig.conversation_history(decrypt(account.access_token_enc), contact.igsid)
    except ig.IGError as e:
        log.info("history @%s: %s", contact.username, e)
        return 0
    finally:
        contact.history_synced = True
        db.commit()
    existing = db.scalars(select(Message).where(Message.contact_id == contact.id)).all()
    keys = {m.ext_id for m in existing if m.ext_id}
    added = 0
    for it in items:
        k = mid_key(it["id"])
        if k in keys:
            continue
        direction = "in" if it["from_id"] == contact.igsid else "out"
        text = (it["text"] or "[media]").strip()
        # ChatFlow allaqachon yozib qo'ygan xabar (mid'siz) — matn va vaqt bo'yicha solishtiramiz
        if direction == "out":
            twin, media = _out_twin(existing, text, it["created_at"], 600)
            if twin and media:
                continue
        else:
            twin = next((m for m in existing if not m.ext_id and m.direction == "in"
                         and m.text in (text[:2000], f"[{text}]"[:2000])
                         and abs((m.created_at - it["created_at"]).total_seconds()) < 600), None)
        if twin:
            twin.ext_id = k
            continue
        db.add(Message(account_id=account.id, contact_id=contact.id, direction=direction,
                       source="user" if direction == "in" else "app", text=text[:2000], ext_id=k,
                       created_at=it["created_at"]))
        keys.add(k)
        added += 1
    if added and items:
        last = items[-1]
        if not contact.last_message_at or contact.last_message_at < last["created_at"]:
            contact.last_message_at = last["created_at"]
            contact.last_message_preview = (last["text"] or "[media]")[:250]
    db.commit()
    return added


def handle_messaging(db: Session, account: IGAccount, event: dict) -> None:
    message = event.get("message") or {}
    if message.get("is_echo"):
        handle_echo(db, account, event)
        return
    sender_id = str((event.get("sender") or {}).get("id") or "")
    if not sender_id or sender_id == account.ig_user_id:
        return
    postback = event.get("postback")
    if not postback and (not message or message.get("is_echo") or message.get("is_deleted")):
        return

    mid = (postback or {}).get("mid") or message.get("mid") or f"{sender_id}:{event.get('timestamp')}"
    if not mark_processed(db, f"in:{mid}"):
        return  # Meta webhook'ni qayta yubordi

    contact = get_contact(db, account, sender_id)
    touch_inbound(db, contact)

    text = message.get("text") or ""
    attachments = message.get("attachments") or []
    qr = (message.get("quick_reply") or {}).get("payload")
    if postback:
        record_message(db, account.id, contact, "in", f"[{postback.get('title') or 'button'}]", "button")
    elif qr:
        record_message(db, account.id, contact, "in", f"[{text or 'button'}]", "button")
    elif any(a.get("type") == "story_mention" for a in attachments):
        record_message(db, account.id, contact, "in", "@ story mention", "story")
    elif (message.get("reply_to") or {}).get("story"):
        record_message(db, account.id, contact, "in", f"↩ story: {text}", "story")
    else:
        record_message(db, account.id, contact, "in", text or echo_media_label(message) or "[media]", "user", mid)

    if account.tg_notify_all and account.tg_chat_id and not postback and not qr:
        who = f"@{contact.username}" if contact.username else (contact.name or contact.igsid)
        notify_telegram(db, account, f"{tgbot.t(account, 'new_msg')} · {who}\n\n{text or '[media]'}", contact)

    if contact.bot_paused():
        if text and not postback and not qr:
            capture_lead(db, account, contact, text)
        order = (postback or {}).get("payload") or qr or ""
        if order.startswith(catalog.ORDER_PREFIX) and order[len(catalog.ORDER_PREFIX):].isdigit() \
                and mark_processed(db, f"p:{mid}"):
            handle_order(db, account, contact, int(order[len(catalog.ORDER_PREFIX):]), use_ai=False)
        return  # operator suhbatni o'z qo'liga olgan

    if postback:
        handle_postback(db, account, contact, postback.get("payload") or "", postback.get("title") or "", mid)
        return
    if qr:
        handle_postback(db, account, contact, qr, text, mid)
        return
    ensure_profile(db, account, contact)

    channel = "tg" if channels.is_tg(contact) else "ig"
    start_param = message.get("tg_start")
    if any(a.get("type") == "story_mention" for a in attachments):
        kind = "story_mention"
    elif (message.get("reply_to") or {}).get("story"):
        kind = "story_reply"
    else:
        kind = "dm"

    if start_param is not None:  # Telegram /start [parametr] — salomlashuv ssenariysi
        flow, trig = find_flow(db, account, "tg_start", start_param, channel=channel)
        if flow and mark_processed(db, f"m:{mid}"):
            for s in db.scalars(select(FlowSession).where(FlowSession.contact_id == contact.id)):
                db.delete(s)
            db.commit()
            start_flow(make_ctx(db, account, contact, flow, incoming=text), trig)
        if flow:
            return
        if cargo.enabled(account) and not contact.fields.get("cargo_code") and mark_processed(db, f"m:{mid}"):
            cargo_send(db, account, contact, cargo.t("start", contact_lang(db, contact)), text, ask_phone=True)
            return  # kargo: ro'yxatdan o'tish — «Raqamni yuborish» tugmasi

    if kind == "dm" and text and not db.scalar(select(FlowSession).where(FlowSession.contact_id == contact.id)):
        capture_lead(db, account, contact, text)
        if message.get("verified_phone") and cargo.enabled(account) and mark_processed(db, f"m:{mid}"):
            lang = contact_lang(db, contact)  # Telegram'da raqam ulashildi -> darhol kod (AI'siz)
            cargo_send(db, account, contact, cargo.render(db, account, contact, "[[cargo_address]]", lang), text)
            return

    if kind == "dm":
        session = db.scalar(select(FlowSession).where(FlowSession.contact_id == contact.id))
        if session:
            if session.expires_at > utcnow():
                if mark_processed(db, f"m:{mid}"):
                    handle_answer(db, account, contact, session, text)
                return
            db.delete(session)
            db.commit()
        if not text:
            return

    flow, trig = find_flow(db, account, kind, text, channel=channel)
    if not flow and kind == "dm" and text and cargo_reply(db, account, contact, text, mid):
        return
    if not flow:
        # Hech bir ssenariy mos kelmadi: AI yordamchi yoki operatorga xabarnoma
        if kind == "dm" and text and mark_processed(db, f"m:{mid}"):
            if not aimanager.reply(db, account, contact, text):
                if account.tg_notify_inbox and account.tg_chat_id and not account.tg_notify_all:
                    notify_telegram(db, account, contact_card(contact, "💬 Direct", f"“{text[:500]}”"), contact)
        return
    if not mark_processed(db, f"m:{mid}"):
        return
    ctx = make_ctx(db, account, contact, flow, incoming=text or f"[{kind}]")
    start_flow(ctx, trig)


def cargo_reply(db: Session, account: IGAccount, contact: Contact, text: str, mid: str) -> bool:
    """Kargo: xabarda trek raqami yoki mijoz kodi bo'lsa — bazadan holatini yuboradi."""
    answer = cargo.lookup(db, account, text, contact_lang(db, contact), contact)
    if not answer or not mark_processed(db, f"m:{mid}"):
        return False
    try:
        channels.send(db, account, contact, {"text": answer[:1000]})
    except ig.IGError as e:
        log_event(db, account, contact, "error", text, f"cargo → {e}")
        return True
    log_event(db, account, contact, "dm_reply", text, answer[:300])
    record_message(db, account.id, contact, "out", answer, "flow")
    return True


def cargo_send(db: Session, account: IGAccount, contact: Contact, text: str, incoming: str, ask_phone: bool = False) -> None:
    try:
        channels.send_text(db, account, contact, text, contact_lang(db, contact), ask_phone=ask_phone)
    except ig.IGError as e:
        log_event(db, account, contact, "error", incoming, f"cargo → {e}")
        return
    log_event(db, account, contact, "dm_reply", incoming, text[:300])
    record_message(db, account.id, contact, "out", text, "flow")


def handle_order(db: Session, account: IGAccount, contact: Contact, product_id: int, use_ai: bool = True) -> None:
    """Mahsulot kartochkasidagi '🛒 Buyurtma berish' tugmasi."""
    from .models import Product
    p = db.get(Product, product_id)
    if not p or p.account_id != account.id:
        return
    fields = contact.fields
    chosen = [x.strip() for x in str(fields.get("product") or "").split(",") if x.strip()]
    if p.name not in chosen:
        chosen.append(p.name)
    fields["product"] = ", ".join(chosen)[:300]  # bir nechta buyurtma — hammasi saqlanadi
    contact.fields = fields
    db.commit()
    src = "⚡ Telegram" if channels.is_tg(contact) else "⚡ Instagram"
    crm.add_note(db, contact, f"🛒 {p.name}" + (f" — {p.price}" if p.price else ""), src)
    if not contact.stage:
        crm.set_stage(db, contact, crm.get_stages(account)[0]["id"], src)
    log_event(db, account, contact, "click", f"[🛒 {p.name}]", p.name)
    if account.tg_chat_id:
        notify_telegram(db, account, contact_card(contact, f"🛒 {p.name}" + (f" — {p.price}" if p.price else "")), contact)
    # AI menejerga biriktirilgan mijoz — suhbatni u davom ettiradi
    if use_ai and aimanager.reply(db, account, contact, f"[🛒 {p.name}]",
                       hint=f"[The customer pressed «Order» on «{p.name}». They have already seen its price and description — "
                            f"do NOT repeat them and add no product tags. In 1-2 short sentences confirm the choice and ask "
                            f"only for the contact details you don't have yet (name, phone, email). If you already have "
                            f"name and phone, just thank them and say a colleague will contact them shortly.]"):
        return
    has_phone = bool(contact.fields.get("phone"))
    lang = contact_lang(db, contact)
    reply = catalog.t(account, "thanks" if has_phone else "ask_phone", lang, p=catalog.localized(db, p, lang)["name"])
    try:
        channels.send_text(db, account, contact, reply, lang, ask_phone=not has_phone)
        record_message(db, account.id, contact, "out", reply, "ai")
    except ig.IGError as e:
        log_event(db, account, contact, "error", p.name, f"order → {e}")


def run_broadcast(broadcast_id: int) -> None:
    """Rassilka: 24 soat ichida yozgan kontaktlarga (teg bo'yicha) xabar yuborish."""
    import json as _json
    import time

    db = SessionLocal()
    try:
        b = db.get(Broadcast, broadcast_id)
        if not b:
            return
        account = db.get(IGAccount, b.account_id)
        buttons = [ig.url_button(x["title"], x["url"]) for x in _json.loads(b.buttons_json or "[]")]
        message = ig.build_message(b.text, buttons)
        for contact in broadcast_audience(db, account.id, b.tag, b.stage or "", b.channel or "ig"):
            if sends_last_hour(db, account.id) >= settings.HOURLY_SEND_LIMIT:
                b.status = "limited"
                break
            text = fill(b.text, contact)
            try:
                channels.send(db, account, contact, ig.build_message(text, buttons) if "{" in b.text else message)
                b.sent += 1
                log_event(db, account, contact, "broadcast", "", text[:200])
                record_message(db, account.id, contact, "out", text, "broadcast")
            except ig.IGError as e:
                b.failed += 1
                log.info("broadcast %s → %s: %s", b.id, contact.igsid, e)
            db.commit()
            time.sleep(0.3)
        else:
            b.status = "done"
        b.finished_at = utcnow()
        db.commit()
    except Exception:
        log.exception("broadcast failed")
        db.rollback()
        b = db.get(Broadcast, broadcast_id)
        if b:
            b.status = "interrupted"
            b.finished_at = utcnow()
            db.commit()
    finally:
        db.close()


def broadcast_window(db: Session, account_id: int, channel: str | None = None) -> list[Contact]:
    """Kimga yozish mumkin. Instagram: oxirgi 23.5 soatda yozganlar (24 soat qoidasi).
    Telegram: botga yozgan hamma mijozlar (cheklov yo'q). channel=None — ikkalasi."""
    since = utcnow() - timedelta(hours=23, minutes=30)
    ig_ok = (Contact.last_inbound_at >= since) & ~Contact.igsid.like("tg:%") & ~Contact.igsid.like("manual:%")
    tg_ok = Contact.igsid.like("tg:%")
    cond = ig_ok if channel == "ig" else tg_ok if channel == "tg" else (ig_ok | tg_ok)
    return db.scalars(select(Contact).where(Contact.account_id == account_id, cond)).all()


def broadcast_audience(db: Session, account_id: int, tag: str = "", stage: str = "",
                       channel: str | None = None) -> list[Contact]:
    return [c for c in broadcast_window(db, account_id, channel)
            if (not tag or tag in c.tags) and (not stage or (c.stage or "") == stage)]


def process_payload(payload: dict) -> None:
    if payload.get("object") != "instagram":
        return
    db = SessionLocal()
    try:
        for entry in payload.get("entry", []):
            account = db.scalar(select(IGAccount).where(IGAccount.ig_user_id == str(entry.get("id"))))
            if not account or not account_owner_active(account):
                continue
            for change in entry.get("changes", []):
                if change.get("field") == "comments":
                    try:
                        handle_comment(db, account, change.get("value") or {})
                    except Exception:
                        db.rollback()
                        log.exception("comment handling failed")
            for event in entry.get("messaging", []):
                try:
                    handle_messaging(db, account, event)
                except Exception:
                    db.rollback()
                    log.exception("message handling failed")
    finally:
        db.close()


# ---------------------------------------------------------------- fon vazifalari

def run_due_jobs() -> int:
    """Kutish bloklari: vaqti kelgan qadamlarni bajarish."""
    db = SessionLocal()
    done = 0
    try:
        jobs = db.scalars(select(ScheduledJob).where(ScheduledJob.run_at <= utcnow())
                          .order_by(ScheduledJob.run_at).limit(100)).all()
        for job in jobs:
            flow, contact = db.get(Flow, job.flow_id), db.get(Contact, job.contact_id)
            node_id = job.node_id
            db.delete(job)
            db.commit()
            if not flow or not contact or not flow.active or not account_owner_active(flow.account):
                continue
            try:
                run_from(make_ctx(db, flow.account, contact, flow, incoming="[delay]"), node_id)
                done += 1
            except Exception:
                db.rollback()
                log.exception("scheduled job failed")
        return done
    finally:
        db.close()


def resubscribe_all() -> None:
    """Yangi webhook maydonlari eski ulangan akkauntlarga ham yoqilsin."""
    db = SessionLocal()
    try:
        for acc in db.scalars(select(IGAccount)).all():
            try:
                token = decrypt(acc.access_token_enc)
                ig.subscribe_webhooks(token)
                me = ig.get_me(token)
                acc.username = me.get("username") or acc.username
                acc.name = me.get("name") or acc.name
                acc.picture_url = me.get("profile_picture_url") or acc.picture_url
                acc.followers = int(me.get("followers_count") or acc.followers or 0)
                db.commit()
                log.info("resubscribe @%s: ok", acc.username)
            except Exception as e:  # noqa: BLE001
                log.warning("resubscribe @%s: %s", acc.username, e)
    finally:
        db.close()


def refresh_expiring_tokens() -> None:
    """Long-lived token 60 kun yashaydi; 10 kun qolganda yangilaymiz."""
    db = SessionLocal()
    try:
        soon = utcnow() + timedelta(days=10)
        for acc in db.scalars(select(IGAccount).where(IGAccount.token_expires_at < soon)).all():
            try:
                token, expires_in = ig.refresh_token(decrypt(acc.access_token_enc))
                acc.access_token_enc = encrypt(token)
                acc.token_expires_at = utcnow() + timedelta(seconds=expires_in or 60 * 86400)
                db.commit()
            except Exception as e:  # noqa: BLE001
                db.rollback()
                if isinstance(e, ig.IGTokenError):
                    from .health import mark_disconnected
                    mark_disconnected(db, acc, str(e))
                    continue
                db.add(EventLog(account_id=acc.id, kind="error", detail=f"token_refresh → {e}"[:1000]))
                db.commit()
        db.query(ProcessedEvent).filter(ProcessedEvent.created_at < utcnow() - timedelta(days=14)).delete()
        db.query(FlowSession).filter(FlowSession.expires_at < utcnow()).delete()
        db.commit()
    finally:
        db.close()


def run_due_reminders() -> int:
    """CRM eslatmalari: vaqti kelgan izohlarni Telegram'ga yuborish."""
    from .models import Note
    db = SessionLocal()
    sent = 0
    try:
        notes = db.scalars(select(Note).where(Note.remind_at <= utcnow(), Note.reminded.is_(False)).limit(100)).all()
        for n in notes:
            n.reminded = True
            db.commit()
            contact = db.get(Contact, n.contact_id)
            if contact and contact.account.tg_bot_token_enc:
                notify_telegram(db, contact.account, contact_card(contact, f"{tgbot.t(contact.account, 'reminder')}: {n.text}"),
                                contact, user_id=n.created_by)
                sent += 1
        return sent
    finally:
        db.close()
