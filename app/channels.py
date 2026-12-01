"""Mijoz bilan muloqot kanallari: Instagram Direct va Telegram.

Telegram kanali — biznesning mijozlar yozadigan boti (xabarnoma botidan alohida). Ikki yo'l:
  * mijoz botga yozadi (t.me/<bot>) — kontakt igsid = "tg:<chat_id>";
  * Telegram Business: egasi botni o'z shaxsiy akkauntiga ulaydi (Premium), mijoz egasining lichkasiga
    yozadi va bot uning nomidan javob beradi — kontakt igsid = "tg:b:<chat_id>".

Dvigatel (ssenariylar, AI sotuvchi, CRM, rassilka) Instagram formatidagi xabar bilan ishlaydi; bu modul
uni Telegram'ga aylantiradi va Telegram hodisalarini Instagram ko'rinishidagi hodisaga o'giradi.
Telegram'da 24 soat qoidasi yo'q — mijoz botni bir marta ishga tushirgan bo'lsa, istalgan vaqtda yozish mumkin.
"""

import hashlib
import json
import re
import logging
import secrets
from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import instagram as ig
from . import services
from .config import settings
from .models import Contact, IGAccount, TgCallback, utcnow
from .security import decrypt

log = logging.getLogger("channels")

TG = "tg:"
TG_BIZ = "tg:b:"
UPDATES = ["message", "callback_query", "business_connection", "business_message"]
CB_MAX = 64  # Telegram callback_data chegarasi (bayt)


def is_tg(contact: Contact) -> bool:
    return contact.igsid.startswith(TG)


def tg_chat(contact: Contact) -> str:
    return contact.igsid.rsplit(":", 1)[-1]


def webhook_url(account: IGAccount) -> str:
    return f"{settings.APP_URL}/tgc/{account.id}"


def business(account: IGAccount) -> dict:
    try:
        data = json.loads(account.tgc_business_json or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def channel_json(account: IGAccount) -> dict:
    biz = business(account)
    return {"connected": bool(account.tgc_bot_token_enc), "bot": account.tgc_bot_username or "",
            "name": account.tgc_bot_name or "", "https": settings.APP_URL.startswith("https://"),
            "business": {"connected": bool(biz.get("id") and biz.get("enabled")), "name": biz.get("name") or "",
                         "can_reply": bool(biz.get("can_reply", True))}}


# ---------------------------------------------------------------- yuborish

def send(db: Session, account: IGAccount, contact: Contact, message: dict) -> dict:
    """Kontakt kanaliga xabar yuboradi. Xato bo'lsa ig.IGError (chaqiruvchilar shuni ushlaydi)."""
    if is_tg(contact):
        return _tg_send(db, account, contact, message)
    return ig.send_dm(decrypt(account.access_token_enc), contact.igsid, message)


def _call(account: IGAccount, contact: Contact, method: str, **params) -> dict:
    if not account.tgc_bot_token_enc:
        raise ig.IGError("telegram_not_connected")
    params["chat_id"] = tg_chat(contact)
    if contact.igsid.startswith(TG_BIZ):
        conn = business(account).get("id")
        if not conn:
            raise ig.IGError("telegram_business_disconnected")
        params["business_connection_id"] = conn
    try:
        return services.telegram_call(account.tgc_bot_token_enc, method, **params) or {}
    except (services.TelegramError, ValueError) as e:
        raise ig.IGError(f"telegram: {e}") from e


def _cb(db: Session, payload: str) -> str:
    if len(payload.encode()) <= CB_MAX:
        return payload
    key = "h:" + hashlib.sha1(payload.encode()).hexdigest()[:20]
    if not db.get(TgCallback, key):
        db.add(TgCallback(key=key, payload=payload))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    return key


def resolve_cb(db: Session, data: str) -> str:
    if data.startswith("h:"):
        row = db.get(TgCallback, data)
        return row.payload if row else ""
    return data


def _keyboard(db: Session, buttons: list[dict]) -> dict | None:
    rows = []
    for b in buttons:
        title = str(b.get("title") or "").strip()[:64]
        if not title:
            continue
        if b.get("type") == "web_url" and str(b.get("url") or "").startswith(("https://", "http://")):
            rows.append([{"text": title, "url": b["url"]}])
        elif b.get("type") == "postback" or b.get("payload"):
            rows.append([{"text": title, "callback_data": _cb(db, str(b.get("payload") or ""))}])
    return {"inline_keyboard": rows} if rows else None


def _with_kb(params: dict, kb: dict | None) -> dict:
    if kb:
        params["reply_markup"] = kb
    return params


def _tg_send(db: Session, account: IGAccount, contact: Contact, message: dict) -> dict:
    if "text" in message and "attachment" not in message:
        qr = [{"type": "postback", "title": q.get("title"), "payload": q.get("payload")}
              for q in message.get("quick_replies") or []]
        return _call(account, contact, "sendMessage", **_with_kb(
            {"text": str(message["text"])[:4000] or "…"}, _keyboard(db, qr)))
    att = message.get("attachment") or {}
    payload = att.get("payload") or {}
    if att.get("type") == "template" and payload.get("template_type") == "button":
        return _call(account, contact, "sendMessage", **_with_kb(
            {"text": str(payload.get("text") or "")[:4000] or "…"}, _keyboard(db, payload.get("buttons") or [])))
    if att.get("type") == "template" and payload.get("template_type") == "generic":
        last = {}
        for el in payload.get("elements") or []:
            text = "\n".join(x for x in (f"🛍 {el.get('title') or ''}", (el.get("subtitle") or "").strip()) if x.strip())
            kb = _keyboard(db, el.get("buttons") or [])
            img = el.get("image_url")
            if img and img.startswith("https://"):
                try:
                    last = _call(account, contact, "sendPhoto", **_with_kb({"photo": img, "caption": text[:1024]}, kb))
                    continue
                except ig.IGError as e:  # rasm ochilmadi — matn bilan yuboramiz
                    log.info("tg photo %s: %s", img, e)
            last = _call(account, contact, "sendMessage", **_with_kb({"text": text[:4000]}, kb))
        return last
    media = {"image": ("sendPhoto", "photo"), "video": ("sendVideo", "video"),
             "audio": ("sendAudio", "audio"), "file": ("sendDocument", "document")}.get(att.get("type") or "")
    if media and payload.get("url"):
        return _call(account, contact, media[0], **{media[1]: payload["url"]})
    raise ig.IGError("telegram: unsupported message")


_PHONE_ASK = re.compile(r"телефон|telefon|phone|рақам|raqam|номер|nomer", re.I)


def asks_phone(text: str) -> bool:
    return bool(_PHONE_ASK.search(text or ""))


def _phone_kb(account: IGAccount, lang: str | None) -> dict:
    from . import catalog
    return {"keyboard": [[{"text": catalog.t(account, "share_phone", lang), "request_contact": True}]],
            "resize_keyboard": True, "one_time_keyboard": True}


def _card(db: Session, account: IGAccount, p, lang: str | None) -> tuple[str, str | None, dict | None]:
    """Telegram mahsulot kartochkasi: to'liq matn (nom, narx, tavsif), rasm va tugmalar."""
    from . import catalog
    loc = catalog.localized(db, p, lang)
    text = "\n".join(x for x in (f"🛍 {loc['name']}", f"💰 {loc['price']}" if loc["price"] else "") if x)
    if (loc["description"] or "").strip():
        text += f"\n\n{loc['description'].strip()}"
    buttons = [{"type": "postback", "title": catalog.t(account, "order_btn", lang), "payload": f"{catalog.ORDER_PREFIX}{p.id}"}]
    if p.url:
        buttons.append({"type": "web_url", "title": catalog.t(account, "more_btn", lang), "url": p.url})
    img = catalog.image_url(p)
    return text, img if img and img.startswith("https://") else None, _keyboard(db, buttons)


def _send_card(account: IGAccount, contact: Contact, text: str, img: str | None, kb: dict | None) -> None:
    if img:
        try:
            if len(text) <= 1024:
                _call(account, contact, "sendPhoto", **_with_kb({"photo": img, "caption": text}, kb))
                return
            _call(account, contact, "sendPhoto", photo=img)
        except ig.IGError as e:  # rasm ochilmadi — matn bilan yuboramiz
            log.info("tg photo %s: %s", img, e)
    _call(account, contact, "sendMessage", **_with_kb({"text": text[:4000]}, kb))


def send_text(db: Session, account: IGAccount, contact: Contact, text: str, lang: str | None = None,
              ask_phone: bool = False) -> None:
    """Oddiy javob; telefon so'ralsa — «Raqamni yuborish» tugmasi (faqat bot chatida, Business'da emas)."""
    if not is_tg(contact):
        send(db, account, contact, {"text": text})
        return
    params = {"text": text[:4000] or "…"}
    if not contact.igsid.startswith(TG_BIZ):
        if ask_phone and not contact.fields.get("phone"):
            params["reply_markup"] = _phone_kb(account, lang)
        elif contact.fields.get("phone"):
            params["reply_markup"] = {"remove_keyboard": True}
    _call(account, contact, "sendMessage", **params)


def send_ai(db: Session, account: IGAccount, contact: Contact, reply: str, products: list, lang: str | None) -> None:
    """AI javobi Telegram'da: mahsulot ma'lumoti bitta to'liq xabarda (rasm + nom + narx + tavsif + tugma).
    Telefon so'ralsa — avval kartochka, keyin savol telefon ulashish tugmasi bilan."""
    ask = bool(reply) and asks_phone(reply) and not contact.fields.get("phone")
    cards = [_card(db, account, p, lang) for p in products[:3]]
    if reply and cards and not ask:
        text, img, kb = cards[0]
        cards[0] = (f"{reply}\n\n{text}", img, kb)
        reply = ""
    if reply and not ask:
        send_text(db, account, contact, reply, lang)
    for text, img, kb in cards:
        _send_card(account, contact, text, img, kb)
    if reply and ask:
        send_text(db, account, contact, reply, lang, ask_phone=True)


def is_member(account: IGAccount, contact: Contact, chat: str) -> bool:
    """Mijoz Telegram kanal/guruhga obunami (bot o'sha kanalda admin bo'lishi kerak). Xato bo'lsa — TelegramError."""
    if not account.tgc_bot_token_enc:
        raise services.TelegramError("telegram_not_connected")
    m = services.telegram_call(account.tgc_bot_token_enc, "getChatMember", chat_id=chat, user_id=int(tg_chat(contact)))
    status = (m or {}).get("status")
    return status in ("creator", "administrator", "member") or (status == "restricted" and bool(m.get("is_member")))


# ---------------------------------------------------------------- profil

def profile(account: IGAccount, contact: Contact) -> dict:
    """Telegram profil rasmi (bo'lsa) -> {"profile_pic": url}. Ism va username xabarning o'zidan olinadi."""
    if not account.tgc_bot_token_enc:
        return {}
    token = decrypt(account.tgc_bot_token_enc)
    try:
        photos = services._tg(token, "getUserProfilePhotos", user_id=int(tg_chat(contact)), limit=1)
        sizes = (photos.get("photos") or [[]])[0]
        if not sizes:
            return {}
        f = services._tg(token, "getFile", file_id=sizes[-1]["file_id"])
        return {"profile_pic": f"https://api.telegram.org/file/bot{token}/{f['file_path']}"} if f.get("file_path") else {}
    except (services.TelegramError, ValueError, KeyError, IndexError):
        return {}


# ---------------------------------------------------------------- kiruvchi hodisalar

def _who(user: dict) -> tuple[str, str]:
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x).strip()
    return str(user.get("username") or "")[:120], name[:120]


def _text(msg: dict) -> tuple[str, list]:
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if msg.get("contact"):
        c = msg["contact"]
        return " ".join(x for x in (c.get("first_name"), c.get("phone_number")) if x), []
    if msg.get("location"):
        loc = msg["location"]
        return f"📍 {loc.get('latitude')}, {loc.get('longitude')}", []
    kind = ("image" if msg.get("photo") or msg.get("sticker") else "video" if msg.get("video") or msg.get("video_note")
            else "audio" if msg.get("voice") or msg.get("audio") else "file" if msg.get("document") else "")
    return text, ([{"type": kind}] if kind else [])


def _contact(db: Session, account: IGAccount, igsid: str, user: dict) -> Contact:
    from .engine import get_contact
    username, name = _who(user)
    contact = get_contact(db, account, igsid, username)
    if name and contact.name != name:
        contact.name = name
        db.commit()
    return contact


def _owner_message(db: Session, account: IGAccount, msg: dict) -> None:
    """Egasi o'zi lichkadan yozdi (Telegram Business) — chatga yozamiz, bot bu mijoz bilan jim turadi."""
    from .engine import AGENT_PAUSE_MINUTES, mark_processed, record_message
    chat = (msg.get("chat") or {})
    if not chat.get("id") or not mark_processed(db, f"tgo:{chat['id']}:{msg.get('message_id')}"):
        return
    contact = _contact(db, account, f"{TG_BIZ}{chat['id']}", chat)
    text, att = _text(msg)
    record_message(db, account.id, contact, "out", text or "[media]", "app")
    contact.unread = 0
    until = utcnow() + timedelta(minutes=AGENT_PAUSE_MINUTES)
    if not contact.bot_paused_until or contact.bot_paused_until < until:
        contact.bot_paused_until = until
    db.commit()


def handle_update(db: Session, account: IGAccount, update: dict) -> None:
    from .engine import handle_messaging

    conn = update.get("business_connection")
    if conn:
        user = conn.get("user") or {}
        rights = conn.get("rights")
        can_reply = rights.get("can_reply", False) if isinstance(rights, dict) else conn.get("can_reply", True)
        account.tgc_business_json = json.dumps({
            "id": conn.get("id"), "user_id": user.get("id"), "name": _who(user)[1] or _who(user)[0],
            "enabled": bool(conn.get("is_enabled")), "can_reply": bool(can_reply)}, ensure_ascii=False)
        db.commit()
        return

    biz = update.get("business_message")
    msg = biz or update.get("message")
    if msg:
        chat = msg.get("chat") or {}
        if chat.get("type", "private") != "private":
            return  # guruh va kanallar e'tiborsiz
        sender = msg.get("from") or {}
        if biz:
            info = business(account)
            if msg.get("sender_business_bot"):
                return  # bot o'zi yuborgan
            if str(sender.get("id")) == str(info.get("user_id")):
                _owner_message(db, account, msg)
                return
            if info.get("id") != msg.get("business_connection_id"):
                return
        elif sender.get("is_bot"):
            return
        igsid = f"{TG_BIZ if biz else TG}{chat.get('id')}"
        contact = _contact(db, account, igsid, sender)
        text, att = _text(msg)
        mid = f"{'tgb' if biz else 'tg'}:{chat.get('id')}:{msg.get('message_id')}"
        event = {"sender": {"id": igsid}, "message": {"mid": mid, "text": text, "attachments": att}}
        shared = msg.get("contact") or {}
        from . import cargo
        if shared.get("phone_number") and str(shared.get("user_id") or "") == str(sender.get("id"))                 and cargo.enabled(account):  # faqat kargo yoqilganda (SMM foydalanuvchilariga ortiqcha maydon yo'q)
            phone_key = cargo.phone_key  # o'z raqami (boshqaning kontakti emas) — Telegram tasdiqlagan
            fields = contact.fields
            fields["phone_verified"] = phone_key(shared["phone_number"])
            contact.fields = fields
            db.commit()
            event["message"]["verified_phone"] = True
        if not biz and (text == "/start" or text.startswith("/start ")):
            event["message"]["tg_start"] = text[6:].strip()
        handle_messaging(db, account, event)
        return

    cb = update.get("callback_query")
    if cb:
        m = cb.get("message") or {}
        chat = m.get("chat") or {}
        biz_conn = m.get("business_connection_id") or ""
        igsid = f"{TG_BIZ if biz_conn else TG}{chat.get('id') or (cb.get('from') or {}).get('id')}"
        try:
            services.telegram_call(account.tgc_bot_token_enc, "answerCallbackQuery", callback_query_id=cb.get("id"))
        except (services.TelegramError, ValueError):
            pass
        data = str(cb.get("data") or "")
        title = next((b.get("text") for row in ((m.get("reply_markup") or {}).get("inline_keyboard") or [])
                      for b in row if b.get("callback_data") == data), "") or "button"
        payload = resolve_cb(db, data)
        if not payload:
            return
        _contact(db, account, igsid, cb.get("from") or {})
        handle_messaging(db, account, {"sender": {"id": igsid},
                                       "postback": {"mid": f"tgcb:{cb.get('id')}", "payload": payload, "title": title}})


# ---------------------------------------------------------------- ulash

def connect(account: IGAccount, token: str) -> dict:
    """Tokenni tekshiradi va webhook o'rnatadi -> getMe natijasi. Xato bo'lsa TelegramError."""
    me = services._tg(token, "getMe")
    if settings.APP_URL.startswith("https://"):
        account.tgc_secret = secrets.token_urlsafe(24)
        services._tg(token, "setWebhook", url=webhook_url(account), secret_token=account.tgc_secret,
                     allowed_updates=UPDATES, drop_pending_updates=True)
    return me or {}

