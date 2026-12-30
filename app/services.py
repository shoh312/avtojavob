"""Tashqi xizmatlar: email (SMTP), AI javoblar (Claude), Telegram xabarnomalar, webhook."""

import ipaddress
import json
import logging
import re
import smtplib
import socket
import ssl
import time
from email.message import EmailMessage
from urllib.parse import urlparse

import anthropic
import httpx
from sqlalchemy.orm import Session

from .plans import get_setting, set_setting
from .security import decrypt, encrypt

log = logging.getLogger("services")
_http = httpx.Client(timeout=10)


# ---------------------------------------------------------------- maxfiy sozlamalar (shifrlangan)

SECRET_KEYS = ("smtp_password", "google_client_secret", "anthropic_api_key", "gemini_api_key")


def get_secret(db: Session, key: str) -> str:
    raw = get_setting(db, key)
    if not raw:
        return ""
    try:
        return decrypt(raw)
    except ValueError:
        return ""


def set_secret(db: Session, key: str, value: str) -> None:
    set_setting(db, key, encrypt(value) if value else "")


# ---------------------------------------------------------------- email

def smtp_config(db: Session) -> dict | None:
    host = get_setting(db, "smtp_host")
    sender = get_setting(db, "smtp_from")
    if not host or not sender:
        return None
    return {"host": host, "port": int(get_setting(db, "smtp_port") or 587), "user": get_setting(db, "smtp_user"),
            "password": get_secret(db, "smtp_password"), "from": sender}


def send_email(cfg: dict, to: str, subject: str, text: str, html: str | None = None) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["from"]
    msg["To"] = to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    ctx = ssl.create_default_context()
    if cfg["port"] == 465:
        with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ctx, timeout=20) as s:
            if cfg["user"]:
                s.login(cfg["user"], cfg["password"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=20) as s:
            s.starttls(context=ctx)
            if cfg["user"]:
                s.login(cfg["user"], cfg["password"])
            s.send_message(msg)


def email_html(title: str, body: str, button: str, url: str) -> str:
    return f"""<div style="font-family:Inter,Arial,sans-serif;max-width:480px;margin:0 auto;padding:32px 24px;color:#111114">
  <div style="font-size:22px;font-weight:800;font-style:italic">Chat<span style="color:#e5161f">Flow</span></div>
  <h1 style="font-size:20px;margin:28px 0 8px">{title}</h1>
  <p style="font-size:15px;line-height:1.6;color:#3a3a42">{body}</p>
  <a href="{url}" style="display:inline-block;margin-top:16px;background:#e5161f;color:#fff;text-decoration:none;
     font-weight:600;padding:12px 22px;border-radius:12px">{button}</a>
  <p style="font-size:12px;color:#a1a1ab;margin-top:28px;word-break:break-all">{url}</p>
</div>"""


# ---------------------------------------------------------------- AI javoblar (Gemini yoki Claude)

# Claude modellari: 1 mln token narxi (kirish, chiqish), USD. chat — AI sotuvchi va tarjimalar (ko'p so'rov, arzon),
# creative — AI kontent va ssenariy yaratish (kam so'rov, sifat muhim)
# Hozircha faqat Haiku (eng arzon): bazada eski sozlama qolgan bo'lsa ham boshqa model ishlatilmaydi
CLAUDE_MODELS = {
    "claude-haiku-5-5": (0.10, 0.50),
}
# Tizim ko'rsatmasidagi shu belgidan oldingi qism o'zgarmas — Claude uni keshlaydi (o'qish 0.1x narx)
CACHE_BREAK = "\n\n<<<dynamic>>>\n"
CACHE_WRITE, CACHE_READ = 1.25, 0.10
CLAUDE_DEFAULT = {"chat": "claude-haiku-5-5", "creative": "claude-haiku-5-5"}
CLAUDE_SETTING = {"chat": "claude_model", "creative": "claude_model_creative"}
AI_MODEL = CLAUDE_DEFAULT["chat"]
GEMINI_DEFAULT_MODEL = "gemini-flash-lite-latest"
GEMINI_FALLBACK_MODEL = "gemini-flash-latest"  # asosiy model band bo'lsa yoki kvotasi tugasa
# auto — avval Gemini (bepul), xato bersa Claude (zaxira)
AI_PROVIDERS = ("gemini", "claude", "auto")
AI_RULES = """You are the Instagram Direct assistant of a business. You reply to customers on the business's behalf.

Rules:
- Reply in the language of the customer's LAST message (Tajik, Russian, Uzbek, English, ...), even if the business \
information or earlier messages are in another language. Translate facts from the business information if needed.
- Use ONLY facts from the business information below — never invent prices, addresses, stock or promises. Never guess \
facts that are not written there (for example, don't claim there is no address or that everything is online unless it \
is stated) — say a manager will clarify instead.
- Always answer the customer's actual question first, with concrete facts from the business information (if a price, \
product or condition is there — say it). Never hold back information that is in the business information.
- Greet only in your first message of the conversation; later messages go straight to the point.
- Keep it short and friendly: plain text, no markdown, at most 3-4 sentences (Instagram shows plain text only).
- Never ask for card numbers, passwords or codes.
"""
AI_NO_LEADS = """- If the answer isn't in the business information, say politely that a manager will reply soon.
"""
AI_LEADS = """- You also collect leads: the customer's name, phone number and email, so a manager can contact them.
- If the customer asks the price (or wants to buy) without saying which product/course, and there are several, \
briefly list them and ask which one interests them — don't send all prices at once.
- When it is clear which product they mean: FIRST give its price and one short benefit, THEN in one short sentence \
ask for their name, phone number and email (for example: "To sign you up, send your name, phone and email").
- If the answer isn't in the business information, ask for their contacts so the manager can reply.
- Ask for the contacts only ONCE. If you already asked, don't repeat — just answer (unless they want to order now). \
If they gave only some of them, you may ask once for the missing ones. Never insist.
"""
AI_LEADS_DONE = """- The customer has already given their phone number — don't ask for it again. If the answer isn't in the business \
information, say a manager will contact them soon.
"""
AI_BUSINESS = """
Business information (written by the owner):
"""


def ai_provider(db: Session) -> str:
    p = get_setting(db, "ai_provider")
    return p if p in AI_PROVIDERS else "gemini"


def ai_available(db: Session) -> bool:
    p = ai_provider(db)
    if p == "auto":
        return bool(get_secret(db, "gemini_api_key") or get_secret(db, "anthropic_api_key"))
    return bool(get_secret(db, "gemini_api_key" if p == "gemini" else "anthropic_api_key"))


def _ai_call(db: Session, system: str, history: list[dict], json_mode: bool = False, max_tokens: int = 2048,
             task: str = "chat", prefer_backup: bool = False) -> tuple[str | None, str | None]:
    """Provayderni tanlaydi. auto: Gemini → xato bo'lsa Claude. prefer_backup — Gemini'ni o'tkazib, darhol Claude."""
    p = ai_provider(db)
    if p != "auto":
        fn = _gemini if p == "gemini" else _claude
        return fn(db, system, history, json_mode=json_mode, max_tokens=max_tokens, task=task)
    has_claude = bool(get_secret(db, "anthropic_api_key"))
    error = ""
    if get_secret(db, "gemini_api_key") and not (prefer_backup and has_claude):
        # zaxira bor — Gemini'da uzoq kutmaymiz (bitta model, 2 urinish)
        text, error = _gemini(db, system, history, json_mode=json_mode, max_tokens=max_tokens, task=task,
                              quick=has_claude)
        if text or not has_claude:
            return text, error
        log.warning("AI auto: Gemini failed (%s) — switching to Claude", error)
    return _claude(db, system, history, json_mode=json_mode, max_tokens=max_tokens, task=task)


def _clean_history(history: list[dict]) -> list[dict]:
    """Birinchi xabar mijozniki bo'lsin, ketma-ket bir xil rollar birlashtirilsin."""
    out: list[dict] = []
    for m in history:
        if not out and m["role"] != "user":
            continue
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n" + m["content"]}
        else:
            out.append(dict(m))
    return out


def claude_model(db: Session, task: str = "chat") -> str:
    m = get_setting(db, CLAUDE_SETTING.get(task, "claude_model"))
    return m if m in CLAUDE_MODELS else CLAUDE_DEFAULT.get(task, AI_MODEL)


def record_usage(db: Session, provider: str, model: str, task: str, inp: int, out: int,
                 cache_write: int = 0, cache_read: int = 0) -> None:
    """Token sarfini yozib boradi; Gemini bepul limitda — narx 0 deb olinadi. Kesh: yozish 1.25x, o'qish 0.1x."""
    from .models import AiUsage

    price = CLAUDE_MODELS.get(model, (0.0, 0.0)) if provider == "claude" else (0.0, 0.0)
    cost = (inp + cache_write * CACHE_WRITE + cache_read * CACHE_READ) * price[0] + out * price[1]
    try:
        db.add(AiUsage(provider=provider, model=model[:60], task=task[:12],
                       input_tokens=int((inp or 0) + cache_write + cache_read),
                       output_tokens=int(out or 0), cost_micro=round(cost)))
        db.commit()
    except Exception:  # noqa: BLE001 — hisob yozilmasa ham javob ketaversin
        db.rollback()
        return
    if provider == "claude":
        check_spend_alert(db)


def spend_alert_config(db: Session) -> tuple[float, float]:
    """(chegara somonida, 1 USD necha somoni). Chegara 0 — ogohlantirish o'chiq."""
    def num(key, default):
        try:
            return max(0.0, float((get_setting(db, key) or "").replace(",", ".") or default))
        except ValueError:
            return default
    return num("ai_alert_tjs", 20.0), num("usd_tjs", 11.0) or 11.0


def month_claude_usd(db: Session) -> float:
    from sqlalchemy import func, select

    from .models import AiUsage
    from .plans import month_start
    micro = db.scalar(select(func.sum(AiUsage.cost_micro)).where(
        AiUsage.provider == "claude", AiUsage.created_at >= month_start())) or 0
    return micro / 1_000_000


def check_spend_alert(db: Session) -> None:
    """Shu oy Claude xarajati chegaradan oshsa — adminlarga oyiga bir marta email va Telegram xabari."""
    from sqlalchemy import select

    from .models import IGAccount, User
    from .plans import month_start
    limit, rate = spend_alert_config(db)
    if not limit:
        return
    month = month_start().strftime("%Y-%m")
    if get_setting(db, "ai_alert_sent") == month:
        return
    usd = month_claude_usd(db)
    if usd * rate < limit:
        return
    set_setting(db, "ai_alert_sent", month)
    text = (f"⚠️ ChatFlow: shu oy Claude AI xarajati {usd * rate:.1f} somoni (${usd:.2f}) — "
            f"{limit:g} somonilik chegaradan oshdi.\nAdmin → Platforma sozlamalari → AI bo'limida batafsil.")
    log.warning("AI spend alert: $%.2f this month", usd)
    admins = db.scalars(select(User).where(User.is_admin.is_(True))).all()
    cfg = smtp_config(db)
    for a in admins:
        if cfg:
            try:
                send_email(cfg, a.email, "ChatFlow: AI xarajati chegaradan oshdi", text)
            except Exception as e:  # noqa: BLE001
                log.warning("spend alert email failed: %s", e)
        acc = db.scalar(select(IGAccount).where(IGAccount.user_id == a.id, IGAccount.tg_bot_token_enc != "",
                                                IGAccount.tg_chat_id != "").limit(1))
        if acc:
            telegram_send(acc.tg_bot_token_enc, acc.tg_chat_id, text)


def _gemini(db: Session, system: str, history: list[dict], json_mode: bool = False,
            max_tokens: int = 2048, task: str = "chat", quick: bool = False) -> tuple[str | None, str | None]:
    key = get_secret(db, "gemini_api_key")
    model = (get_setting(db, "gemini_model") or GEMINI_DEFAULT_MODEL).strip()
    body = {
        "system_instruction": {"parts": [{"text": system.replace(CACHE_BREAK, "\n\n")}]},
        "contents": [{"role": "model" if m["role"] == "assistant" else "user",
                      "parts": [*({"inline_data": {"mime_type": "image/jpeg", "data": b}} for b in m.get("images") or []),
                                {"text": m["content"]}]}
                     for m in history],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.4,
                             **({"responseMimeType": "application/json"} if json_mode else {})},
    }
    # Gemini band bo'lsa (503/500/504) — qisqa kutib qayta urinamiz; kvota (429) yoki baribir band bo'lsa — zaxira model
    fallback = GEMINI_FALLBACK_MODEL if model != GEMINI_FALLBACK_MODEL else GEMINI_DEFAULT_MODEL
    error = ""
    for mdl, tries in (((model, 2),) if quick else ((model, 3), (fallback, 2))):
        for attempt in range(tries):
            if attempt:
                time.sleep(1.5 * attempt)
            try:
                r = _http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent",
                               headers={"x-goog-api-key": key}, json=body, timeout=60)
                data = r.json()
            except (httpx.HTTPError, ValueError) as e:
                error = f"connection: {e}"[:300]
                continue
            if r.status_code < 400:
                um = data.get("usageMetadata") or {}
                record_usage(db, "gemini", mdl, task, um.get("promptTokenCount") or 0,
                             (um.get("candidatesTokenCount") or 0) + (um.get("thoughtsTokenCount") or 0))
                return _gemini_text(data, json_mode)
            err = (data.get("error") or {}) if isinstance(data, dict) else {}
            error = f"HTTP {r.status_code}: {err.get('message') or r.text[:200]}"[:300]
            if r.status_code not in GEMINI_RETRY:
                return None, error  # kalit noto'g'ri, so'rov xato va h.k. — qayta urinish foydasiz
            log.warning("gemini %s busy (%s), attempt %d", mdl, r.status_code, attempt + 1)
            if r.status_code == 429:
                break  # kvota: shu modelda kutish foyda bermaydi
    return None, error


GEMINI_RETRY = {429, 500, 502, 503, 504}


def _gemini_text(data: dict, json_mode: bool) -> tuple[str | None, str | None]:
    if (data.get("promptFeedback") or {}).get("blockReason"):
        return None, f"blocked: {data['promptFeedback']['blockReason']}"
    cand = (data.get("candidates") or [{}])[0]
    if cand.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"):
        return None, f"blocked: {cand['finishReason']}"
    if json_mode and cand.get("finishReason") == "MAX_TOKENS":  # chala JSON baribir yaroqsiz
        return None, "too long (MAX_TOKENS)"
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought"))
    return text.strip() or None, None if text.strip() else "empty answer"


def _claude(db: Session, system: str, history: list[dict], json_mode: bool = False,
            max_tokens: int = 2000, task: str = "chat") -> tuple[str | None, str | None]:
    client = anthropic.Anthropic(api_key=get_secret(db, "anthropic_api_key"), timeout=90, max_retries=2)
    model = claude_model(db, task)
    stable, cut, dynamic = system.partition(CACHE_BREAK)
    if cut:  # AI sotuvchi: o'zgarmas qism har javobda qayta o'qiladi — keshlaymiz (o'qish 0.1x)
        blocks = [{"type": "text", "text": stable, "cache_control": {"type": "ephemeral"}}]
        if dynamic.strip():
            blocks.append({"type": "text", "text": dynamic})
    else:  # bir martalik so'rov (kontent, tarjima): kesh yozish 1.25x turadi va hech qachon o'qilmaydi
        blocks = [{"type": "text", "text": stable}]
    # rasmlar (videodan olingan kadrlar) — matndan oldin, Claude image bloklari sifatida
    messages = [{"role": m["role"], "content": [*({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                                                 "data": b}} for b in m["images"]),
                                                {"type": "text", "text": m["content"]}]}
                if m.get("images") else {"role": m["role"], "content": m["content"]} for m in history]
    params = {"model": model, "max_tokens": max_tokens, "system": blocks, "messages": messages,
              "output_config": {"effort": "low" if task == "chat" else "medium"}}
    if model.startswith("claude-haiku-5"):
        # "o'ylash" tokenlari chiqish narxida (eng qimmat qism); chat va kontent uchun aniq ko'rsatmalar yetarli
        params["thinking"] = {"type": "disabled"}
    try:
        response = client.messages.create(**params)
    except anthropic.RateLimitError as e:
        return None, f"rate limit: {e}"[:300]
    except anthropic.APIStatusError as e:
        return None, f"HTTP {e.status_code}: {e.message}"[:300]
    except anthropic.APIConnectionError as e:
        return None, f"connection: {e}"[:300]
    usage = response.usage
    record_usage(db, "claude", model, task, usage.input_tokens or 0, usage.output_tokens or 0,
                 cache_write=getattr(usage, "cache_creation_input_tokens", 0) or 0,
                 cache_read=getattr(usage, "cache_read_input_tokens", 0) or 0)
    if response.stop_reason == "refusal":
        return None, "refusal"
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    return text or None, None if text else "empty answer"


AI_CATALOG = """- The business has a product catalog (below). When the customer asks about price or products without saying \
which one, and there are several, briefly list the product names and ask which one they mean.
- When you talk about specific products, put their tags at the very end of your reply, e.g. [[product:12]] \
(at most 3). The customer will automatically get a card with the photo, price and an "Order" button — don't paste \
links or repeat all details yourself.
"""


_UZ_WORDS = {"salom", "assalomu", "narx", "narxi", "qancha", "bormi", "kerak", "rahmat", "nima", "qanday", "qachon",
             "yozilmoqchiman", "kurs", "kursi", "bor", "yo'q", "ha", "siz", "men", "bilan", "uchun", "qayerda", "manzil"}
_EN_WORDS = {"the", "is", "are", "how", "much", "price", "hello", "hi", "want", "what", "do", "you", "have", "can",
             "where", "when", "please", "thanks", "course", "cost"}
_TJ_WORDS = {"салом", "чанд", "нарх", "нархаш", "ман", "мехоҳам", "мехохам", "ҳаст", "хаст", "кадом", "дорам", "доред",
             "чӣ", "чи", "аст", "рахмат", "раҳмат", "кай", "куҷо", "кучо"}


def detect_lang(text: str) -> str | None:
    """Mijoz xabari tili (AI'ga aniq ko'rsatish uchun). Aniqlab bo'lmasa — None."""
    t = (text or "").lower()
    letters = [ch for ch in t if ch.isalpha()]
    if len(letters) < 2:
        return None
    cyr = sum(1 for ch in letters if "\u0400" <= ch <= "\u04ff")
    words = set(re.findall(r"[\w']+", t.replace("\u2018", "'").replace("\u02bb", "'")))
    if cyr * 2 >= len(letters):
        if any(ch in t for ch in "ӣӯқғҳҷ") or words & _TJ_WORDS:
            return "Tajik"
        if "ў" in t:
            return "Uzbek"
        return "Russian"
    if "o'" in t or "g'" in t or words & _UZ_WORDS:
        return "Uzbek"
    if words & _EN_WORDS:
        return "English"
    return None


LANG_CODES = {"Russian": "ru", "Tajik": "tj", "Uzbek": "uz", "English": "en"}
# Tugma nomlari (masalan "🛒 Заказать") mijozning tilini ko'rsatmaydi
_BUTTON_TITLES = {"🛒 buyurtma berish", "🛒 заказать", "🛒 фармоиш додан", "🛒 order", "batafsil", "подробнее",
                  "муфассал", "details"}


def conversation_lang(texts: list[str]) -> str | None:
    """Mijoz xabarlari (eskidan yangiga) -> oxirgi aniqlanadigan til nomi."""
    for text in reversed(texts):
        for line in reversed((text or "").splitlines()):
            line = line.strip()
            if not line or line.startswith("[") or line.lower() in _BUTTON_TITLES:
                continue
            lang = detect_lang(line)
            if lang:
                return lang
    return None


def language_hint(history: list[dict]) -> str:
    lang = conversation_lang([h["content"] for h in history if h.get("role") == "user"])
    return (f"\n\nIMPORTANT: the customer's last message is in {lang}. Write your whole reply to the customer in {lang}."
            if lang else "")


def build_system(business_prompt: str, leads: str = "off", catalog: str = "") -> str:
    """leads: off | ask (telefon so'rash) | done (telefon allaqachon olingan)."""
    rules = {"ask": AI_LEADS, "done": AI_LEADS_DONE}.get(leads, AI_NO_LEADS)
    out = AI_RULES + rules + (AI_CATALOG if catalog else "") + AI_BUSINESS + (business_prompt.strip() or "(no information provided)")
    if catalog:
        out += "\n\nProduct catalog:\n" + catalog
    return out + "\n\nReminder: reply in the language of the customer's last message."


def ai_generate(db: Session, business_prompt: str, history: list[dict], leads: str = "off",
                catalog: str = "") -> tuple[str | None, str | None]:
    """(javob, xato). history: [{"role": "user"|"assistant", "content": str}, ...] — oxirgisi mijozniki."""
    if not ai_available(db):
        return None, "not configured"
    history = _clean_history(history)
    if not history:
        return None, "empty history"
    system = build_system(business_prompt, leads, catalog) + language_hint(history)
    text, error = _ai_call(db, system, history)
    if error:
        log.warning("AI (%s): %s", ai_provider(db), error)
    return (text[:950] if text else None), error


def ai_complete(db: Session, system: str, user_text: str, json_mode: bool = False,
                max_tokens: int = 8000, task: str = "chat", prefer_backup: bool = False,
                images: list[str] | None = None) -> tuple[str | None, str | None]:
    """Bir martalik so'rov. task="creative" — AI kontent va ssenariy yaratish (sifatliroq model).
    images — base64 JPEG ro'yxati (masalan, videodan olingan kadrlar)."""
    if not ai_available(db):
        return None, "not configured"
    msg = {"role": "user", "content": user_text, **({"images": images} if images else {})}
    return _ai_call(db, system, [msg], json_mode=json_mode, max_tokens=max_tokens,
                    task=task, prefer_backup=prefer_backup)


def ai_chat_json(db: Session, system: str, history: list[dict],
                 prefer_backup: bool = False) -> tuple[str | None, str | None]:
    """Suhbat tarixi bilan JSON javob (AI sotuvchi)."""
    if not ai_available(db):
        return None, "not configured"
    history = _clean_history(history)
    if not history:
        return None, "empty history"
    return _ai_call(db, system, history, json_mode=True, max_tokens=2048, prefer_backup=prefer_backup)


def ai_converse(db: Session, system: str, history: list[dict], json_mode: bool = True, max_tokens: int = 1200,
                task: str = "chat", prefer_backup: bool = False) -> tuple[str | None, str | None]:
    """Ko'p xabarli suhbat (AI kontent chati). Tarix chaqiruvchi tomonidan qisqartirilgan bo'lishi kerak."""
    if not ai_available(db):
        return None, "not configured"
    history = _clean_history(history)
    if not history:
        return None, "empty history"
    return _ai_call(db, system, history, json_mode=json_mode, max_tokens=max_tokens, task=task,
                    prefer_backup=prefer_backup)


def has_backup(db: Session) -> bool:
    """auto rejimida Claude zaxirasi bormi (yaroqsiz javobni qayta so'rash uchun)."""
    return ai_provider(db) == "auto" and bool(get_secret(db, "anthropic_api_key"))


def ai_reply(db: Session, business_prompt: str, history: list[dict], leads: str = "off", catalog: str = "") -> str | None:
    return ai_generate(db, business_prompt, history, leads, catalog)[0]


# ---------------------------------------------------------------- Telegram

class TelegramError(Exception):
    pass


def _tg(token: str, method: str, **params) -> dict:
    try:
        r = _http.post(f"https://api.telegram.org/bot{token}/{method}", json=params)
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise TelegramError(str(e)) from e
    if not data.get("ok"):
        raise TelegramError(data.get("description") or "telegram error")
    return data["result"]


def telegram_connect(token: str, webhook: str | None = None, secret: str | None = None) -> tuple[str, str]:
    """Botni tekshiradi, unga oxirgi yozgan chatni topadi va webhook o'rnatadi -> (chat_id, title)."""
    me = _tg(token, "getMe")
    try:
        _tg(token, "deleteWebhook")  # getUpdates webhook bilan birga ishlamaydi
    except TelegramError:
        pass
    updates = _tg(token, "getUpdates", limit=50)
    chat = _last_chat(updates)
    if webhook and webhook.startswith("https://"):
        _tg(token, "setWebhook", url=webhook, secret_token=secret, allowed_updates=["message", "callback_query"])
    global LAST_BOT_USERNAME
    LAST_BOT_USERNAME = (me or {}).get("username") or ""
    return chat


LAST_BOT_USERNAME = ""


def _last_chat(updates: list) -> tuple[str, str]:
    for upd in reversed(updates):
        msg = upd.get("message") or upd.get("channel_post") or upd.get("my_chat_member") or {}
        chat = msg.get("chat")
        if chat:
            title = chat.get("title") or " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) \
                or chat.get("username") or str(chat["id"])
            return str(chat["id"]), title
    raise TelegramError("no_chat")


def telegram_send(token_enc: str, chat_id: str, text: str, reply_markup: dict | None = None, **extra) -> int | None:
    """Xabar yuboradi; Telegram'dagi message_id ni qaytaradi (xato bo'lsa — None)."""
    if not token_enc or not chat_id:
        return None
    params = {"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": True, **extra}
    if reply_markup:
        params["reply_markup"] = reply_markup
    try:
        result = _tg(decrypt(token_enc), "sendMessage", **params)
        return result.get("message_id") if isinstance(result, dict) else None
    except (TelegramError, ValueError) as e:
        log.warning("telegram: %s", e)
        return None


def telegram_call(token_enc: str, method: str, **params):
    return _tg(decrypt(token_enc), method, **params)


# ---------------------------------------------------------------- webhook

def safe_url(url: str) -> bool:
    """Ichki tarmoq manzillariga (SSRF) so'rov yuborilmasin."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        for info in socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except (ValueError, socket.gaierror, UnicodeError):
        return False


def send_webhook(url: str, payload: dict) -> dict:
    """POST JSON -> {"ok", "status", "error", "ms", "body"} (body: javobning boshi)."""
    import time as _time
    if not safe_url(url):
        return {"ok": False, "status": 0, "error": "blocked_url", "ms": 0, "body": ""}
    t0 = _time.monotonic()
    try:
        r = _http.post(url, content=json.dumps(payload, ensure_ascii=False).encode(),
                       headers={"Content-Type": "application/json", "User-Agent": "ChatFlow-Webhook/1.0"},
                       follow_redirects=False)
    except httpx.HTTPError as e:
        return {"ok": False, "status": 0, "error": str(e)[:200] or type(e).__name__,
                "ms": int((_time.monotonic() - t0) * 1000), "body": ""}
    ms = int((_time.monotonic() - t0) * 1000)
    ok = r.status_code < 400
    return {"ok": ok, "status": r.status_code, "error": "" if ok else f"HTTP {r.status_code}", "ms": ms,
            "body": (r.text or "")[:300]}


def post_webhook(url: str, payload: dict) -> str | None:
    """Xato bo'lsa matnini qaytaradi."""
    res = send_webhook(url, payload)
    return None if res["ok"] else res["error"]
