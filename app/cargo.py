"""Kargo moduli (Xitoy → Tojikiston): mijoz kodi, ombor manzili, tarif kalkulyatori, posilkalar va partiyalar.

  * Egasi Xitoy omboridan kelgan Excel/CSV ni yuklaydi (trek, mijoz kodi, vazn) — posilkalar partiyaga yoziladi.
  * Partiya statusi o'zgarsa (Xitoyda → Yo'lda → Keldi → Berildi), o'sha kodli mijozlarga xabar o'zi boradi.
  * Mijoz trek yoki kodini yozsa — bot bazadan javob beradi (AI emas, shuning uchun xato bo'lmaydi).
  * AI: [[calc:<tarif>:<kg>]] — narxni server aniq hisoblaydi; [[cargo_address]] — mijozga kod beriladi va manzil.
"""

import csv
import io
import json
import logging
import re
import threading
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import CargoParcel, Contact, IGAccount, utcnow

log = logging.getLogger("cargo")

STATUSES = ("china", "transit", "arrived", "delivered")
ICON = {"china": "🏭", "transit": "🚚", "arrived": "📍", "delivered": "✅"}
TXT = {
    "china": {"uz": "Xitoy omborida", "ru": "На складе в Китае", "tj": "Дар анбори Хитой", "en": "At the China warehouse"},
    "transit": {"uz": "Yo'lda", "ru": "В пути", "tj": "Дар роҳ", "en": "In transit"},
    "arrived": {"uz": "{city}ga keldi", "ru": "Прибыл в {city}", "tj": "Ба {city} расид", "en": "Arrived in {city}"},
    "delivered": {"uz": "Topshirildi", "ru": "Выдан", "tj": "Супорида шуд", "en": "Delivered"},
    "kg": {"uz": "kg", "ru": "кг", "tj": "кг", "en": "kg"},
    "days": {"uz": "kun", "ru": "дн.", "tj": "рӯз", "en": "days"},
    "batch": {"uz": "Partiya", "ru": "Партия", "tj": "Партия", "en": "Batch"},
    "not_found": {"uz": "🔎 {q} bo'yicha posilka hali topilmadi. Ombor qabul qilgach, bu yerda ko'rinadi. Trek raqamini tekshirib ko'ring.",
                  "ru": "🔎 По {q} посылка пока не найдена. Она появится, когда склад её примет. Проверьте трек-номер.",
                  "tj": "🔎 Бо {q} посылка ҳоло ёфт нашуд. Вақте анбор қабул кунад, дар ин ҷо пайдо мешавад. Трек-рақамро тафтиш кунед.",
                  "en": "🔎 No parcel found for {q} yet. It will appear once the warehouse receives it. Please check the track number."},
    "update": {"uz": "📦 Posilkalaringiz holati yangilandi: {status}", "ru": "📦 Статус ваших посылок обновлён: {status}",
               "tj": "📦 Ҳолати посылкаҳои шумо нав шуд: {status}", "en": "📦 Your parcels' status changed: {status}"},
    "total": {"uz": "Jami: {n} ta, {kg} kg", "ru": "Всего: {n} шт., {kg} кг", "tj": "Ҳамагӣ: {n} адад, {kg} кг",
              "en": "Total: {n} pcs, {kg} kg"},
    "address": {"uz": "🏭 Xitoydagi ombor manzili:", "ru": "🏭 Адрес склада в Китае:", "tj": "🏭 Суроғаи анбор дар Хитой:",
                "en": "🏭 China warehouse address:"},
    "code": {"uz": "🔑 Sizning kodingiz: {code} — har bir buyurtmada manzilga qo'shib yozing.",
             "ru": "🔑 Ваш код: {code} — указывайте его в адресе при каждом заказе.",
             "tj": "🔑 Рамзи шумо: {code} — дар ҳар фармоиш ба суроға илова кунед.",
             "en": "🔑 Your code: {code} — add it to the address in every order."},
}
TXT.update({
    "new_client": {"uz": "Yangi kargo mijoz", "ru": "Новый клиент карго", "tj": "Мизоҷи нави карго", "en": "New cargo client"},
    "already": {"uz": "✅ Siz allaqachon ro'yxatdan o'tgansiz, kodingiz: {code}. Qayta ro'yxatdan o'tish shart emas.",
                "ru": "✅ Вы уже зарегистрированы, ваш код: {code}. Повторно регистрироваться не нужно.",
                "tj": "✅ Шумо аллакай сабти ном шудаед, рамзи шумо: {code}. Дубора сабти ном лозим нест.",
                "en": "✅ You're already registered, your code: {code}. No need to register again."},
    "need_reg": {"uz": "📝 Kod olish uchun ismingiz va telefon raqamingizni yuboring.",
                 "ru": "📝 Чтобы получить код, отправьте ваше имя и номер телефона.",
                 "tj": "📝 Барои гирифтани рамз ном ва рақами телефони худро фиристед.",
                 "en": "📝 To get your code, please send your name and phone number."},
})
TXT.update({
    "start": {"uz": "👋 Xush kelibsiz! Ro'yxatdan o'tish va shaxsiy kodingizni olish uchun pastdagi «📱 Raqamni yuborish» tugmasini bosing.",
              "ru": "👋 Добро пожаловать! Чтобы зарегистрироваться и получить личный код, нажмите кнопку «📱 Отправить номер» ниже.",
              "tj": "👋 Хуш омадед! Барои сабти ном ва гирифтани рамзи шахсӣ тугмаи «📱 Фиристодани рақам»-ро дар поён пахш кунед.",
              "en": "👋 Welcome! To register and get your personal code, tap «📱 Share phone number» below."},
    "pending": {"uz": "🔍 Bu raqam bilan ro'yxatdan o'tgan mijoz topildi. Xavfsizlik uchun menejer tasdiqlaydi — tez orada kodingizni yuboramiz.",
                "ru": "🔍 Найден клиент с этим номером. Для безопасности менеджер подтвердит привязку — скоро пришлём ваш код.",
                "tj": "🔍 Мизоҷ бо ин рақам ёфт шуд. Барои амният менеҷер тасдиқ мекунад — ба зудӣ рамзатонро мефиристем.",
                "en": "🔍 We found a client with this number. For security a manager will confirm it — we'll send your code shortly."},
    "linked": {"uz": "✅ Tasdiqlandi! Sizning kodingiz: {code}.", "ru": "✅ Подтверждено! Ваш код: {code}.",
               "tj": "✅ Тасдиқ шуд! Рамзи шумо: {code}.", "en": "✅ Confirmed! Your code: {code}."},
    "rejected": {"uz": "❌ Raqamni tasdiqlab bo'lmadi. Ofisimizga murojaat qiling yoki ro'yxatdan o'tgan raqamingizni yuboring.",
                 "ru": "❌ Не удалось подтвердить номер. Обратитесь в наш офис или отправьте номер, с которым регистрировались.",
                 "tj": "❌ Рақамро тасдиқ карда натавонистем. Ба офиси мо муроҷиат кунед ё рақами сабтшудаатонро фиристед.",
                 "en": "❌ We couldn't confirm the number. Please contact our office or send the number you registered with."},
    "not_yours": {"uz": "🔒 Bu kod sizning chatingizga bog'lanmagan. Posilkalaringizni ko'rish uchun ro'yxatdan o'tgan telefon raqamingizni yuboring yoki trek raqamini yozing.",
                  "ru": "🔒 Этот код не привязан к вашему чату. Чтобы видеть свои посылки, отправьте номер телефона, с которым регистрировались, или напишите трек-номер.",
                  "tj": "🔒 Ин рамз ба чати шумо пайваст нест. Барои дидани посылкаҳо рақами телефони сабтшударо фиристед ё трек-рақамро нависед.",
                  "en": "🔒 This code isn't linked to your chat. To see your parcels, send the phone number you registered with or write the track number."},
    # menejerga (Telegram xabarnoma boti)
    "confirm_q": {"uz": "🔐 Kodni bog'lash so'rovi\n{who} {phone} raqamini yubordi. Bu raqam {code} ({name}) mijozniki.\nShu chatga bog'laymi?",
                  "ru": "🔐 Запрос привязки кода\n{who} отправил номер {phone}. Этот номер у клиента {code} ({name}).\nПривязать к этому чату?",
                  "tj": "🔐 Дархости пайвасти рамз\n{who} рақами {phone}-ро фиристод. Ин рақами мизоҷ {code} ({name}) аст.\nБа ин чат пайваст кунам?",
                  "en": "🔐 Code link request\n{who} sent the number {phone}. It belongs to client {code} ({name}).\nLink it to this chat?"},
    "btn_yes": {"uz": "✅ Bog'lash", "ru": "✅ Привязать", "tj": "✅ Пайваст кардан", "en": "✅ Link"},
    "btn_no": {"uz": "❌ Rad etish", "ru": "❌ Отклонить", "tj": "❌ Рад кардан", "en": "❌ Reject"},
    "done_yes": {"uz": "✅ Bog'landi: {code}", "ru": "✅ Привязан: {code}", "tj": "✅ Пайваст шуд: {code}", "en": "✅ Linked: {code}"},
    "done_no": {"uz": "❌ Rad etildi", "ru": "❌ Отклонено", "tj": "❌ Рад шуд", "en": "❌ Rejected"},
})
DEFAULTS = {"enabled": False, "prefix": "CF", "next": 1001, "address": "", "city": "Душанбе", "currency": "$",
            "tariffs": []}
CALC_TAG = re.compile(r"\[\[\s*calc\s*:\s*([\w-]+)\s*:\s*([\d.,]+)\s*\]\]", re.I)
ADDR_TAG = re.compile(r"\[\[\s*cargo_address\s*\]\]", re.I)
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{5,39}")


def t(key: str, lang: str | None, **kw) -> str:
    return (TXT[key].get(lang or "ru") or TXT[key]["ru"]).format(**kw)


def status_text(s: dict, status: str, lang: str | None) -> str:
    return f"{ICON.get(status, '📦')} {t(status, lang, city=s.get('city') or '')}"


def num(v) -> float | None:
    try:
        return float(str(v).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None


def fmt(x: float) -> str:
    return f"{round(x, 2):g}"


# ---------------------------------------------------------------- sozlamalar

def settings(account: IGAccount) -> dict:
    try:
        data = json.loads(account.cargo_json or "{}")
    except ValueError:
        data = {}
    return {**DEFAULTS, **(data if isinstance(data, dict) else {})}


def enabled(account: IGAccount) -> bool:
    return bool(settings(account).get("enabled"))


def save_settings(account: IGAccount, raw: dict) -> dict | str:
    s = settings(account)
    if "enabled" in raw:
        s["enabled"] = bool(raw["enabled"])
    if "prefix" in raw:
        prefix = str(raw["prefix"] or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{1,5}", prefix):
            return "cargo_prefix"
        s["prefix"] = prefix
    for key, limit in (("address", 1000), ("city", 40), ("currency", 8)):
        if key in raw:
            s[key] = str(raw[key] or "").strip()[:limit]
    if "tariffs" in raw:
        tariffs = []
        for i, x in enumerate((raw["tariffs"] or [])[:10]):
            name, per_kg = str(x.get("name") or "").strip()[:40], num(x.get("per_kg"))
            if not name or per_kg is None or per_kg <= 0:
                return "cargo_tariff"
            tariffs.append({"id": f"t{i + 1}", "name": name, "per_kg": per_kg,
                            "min_kg": max(0.0, num(x.get("min_kg")) or 0.0), "days": str(x.get("days") or "").strip()[:20]})
        s["tariffs"] = tariffs
    account.cargo_json = json.dumps(s, ensure_ascii=False)
    return s


# ---------------------------------------------------------------- mijoz kodi

def _code_like(code: str) -> str:
    return f'%"cargo_code": "{code}"%'


def norm_code(account: IGAccount, raw: str) -> str:
    code = re.sub(r"\s+", "", raw or "").upper()[:32]
    prefix = settings(account)["prefix"]
    m = re.fullmatch(rf"{re.escape(prefix)}-?(\d+)", code)
    return f"{prefix}-{m.group(1)}" if m else code


def contact_by_code(db: Session, account_id: int, code: str) -> Contact | None:
    return db.scalar(select(Contact).where(Contact.account_id == account_id,
                                           Contact.fields_json.like(_code_like(code.upper()))).limit(1))


def phone_key(phone: str) -> str:
    """Telefonni solishtirish uchun: oxirgi 9 raqam (+992 / 992 / 0 farqi muhim emas)."""
    d = re.sub(r"\D", "", phone or "")
    return d[-9:] if len(d) >= 9 else ""


def _coded(db: Session, account_id: int):
    return db.scalars(select(Contact).where(Contact.account_id == account_id,
                                            Contact.fields_json.like('%"cargo_code": "%'))).all()


def verified(contact: Contact) -> bool:
    """Telefon Telegram'ning «Raqamni yuborish» tugmasi bilan (o'z raqami) yuborilganmi."""
    key = phone_key(contact.fields.get("phone") or "")
    return bool(key) and contact.fields.get("phone_verified") == key


def _drop_pending(db: Session, contact: Contact) -> None:
    if "cargo_pending" in contact.fields:
        fields = contact.fields
        fields.pop("cargo_pending", None)
        contact.fields = fields
        db.commit()


def link_by_phone(db: Session, account: IGAccount, contact: Contact, confirmed: bool = False) -> str:
    """Eski mijoz: telefoni bazadagi mijozga mos kelsa — uning kodi shu kontaktga o'tadi. -> kod yoki ''.
    Xavfsizlik: begona raqamni yozib, boshqaning kodini olib bo'lmasin — raqam Telegram'da tasdiqlangan bo'lsa
    darhol bog'lanadi, aks holda (Instagram, qo'lda yozilgan raqam) menejer tasdiqlaydi (cargo_pending)."""
    if contact.fields.get("cargo_code") or not account.cargo_json or not enabled(account):
        return str(contact.fields.get("cargo_code") or "")
    key = phone_key(contact.fields.get("phone") or "")
    other = next((c for c in _coded(db, account.id)
                  if c.id != contact.id and phone_key(c.fields.get("phone") or "") == key), None) if key else None
    if not other:
        _drop_pending(db, contact)
        return ""
    code = other.fields["cargo_code"]
    if not (confirmed or verified(contact)):
        _ask_confirm(db, account, contact, other, code)
        return ""
    of = other.fields
    of.pop("cargo_code", None)
    other.fields = of
    fields = contact.fields
    fields["cargo_code"] = code
    fields.pop("cargo_pending", None)
    contact.fields = fields
    if not contact.name and other.name:
        contact.name = other.name
    if other.igsid.startswith("manual:") and not other.last_message_at:
        db.delete(other)  # qo'lda/import bilan kiritilgan nusxa — endi haqiqiy chat bilan bog'landi
    db.commit()
    return code


def _owner_lang(account: IGAccount) -> str:
    return (account.user.lang if account.user else None) or "ru"


def _ask_confirm(db: Session, account: IGAccount, contact: Contact, other: Contact, code: str) -> None:
    from .engine import mark_processed
    from . import tgbot
    if contact.fields.get("cargo_pending") != code:
        fields = contact.fields
        fields["cargo_pending"] = code
        contact.fields = fields
        db.commit()
    if not mark_processed(db, f"cargo_pending:{contact.id}:{code}"):
        return  # menejerga allaqachon yuborilgan
    lang = _owner_lang(account)
    who = f"@{contact.username}" if contact.username else (contact.name or "—")
    text = t("confirm_q", lang, who=who, phone=contact.fields.get("phone") or "", code=code, name=other.name or "—")
    tgbot.notify(db, account, text, contact, buttons=[[{"text": t("btn_yes", lang), "callback_data": f"cy:{contact.id}"},
                                                       {"text": t("btn_no", lang), "callback_data": f"cn:{contact.id}"}]])


def address_block(s: dict, code: str, lang: str | None) -> str:
    address = (s.get("address") or "").replace("{code}", code)
    return f"\n{t('address', lang)}\n{address}\n\n{t('code', lang, code=code)}\n" if address else \
        f"\n{t('code', lang, code=code)}\n"


def confirm_link(db: Session, account: IGAccount, contact: Contact, ok: bool) -> str:
    """Menejer qarori: bog'lash yoki rad etish; mijozga xabar boradi. -> kod / 'rejected' / '' (so'rov yo'q)."""
    from . import channels, instagram as ig
    from .engine import contact_lang, record_message
    if not contact.fields.get("cargo_pending") or contact.fields.get("cargo_code"):
        _drop_pending(db, contact)
        return ""
    lang = contact_lang(db, contact)
    if ok:
        result = link_by_phone(db, account, contact, confirmed=True)
        if not result:
            return ""
        msg = t("linked", lang, code=result) + "\n" + address_block(settings(account), result, lang)
    else:
        _drop_pending(db, contact)
        result, msg = "rejected", t("rejected", lang)
    msg = re.sub(r"\n{3,}", "\n\n", msg).strip()
    try:
        channels.send(db, account, contact, {"text": msg[:1000]})
        record_message(db, account.id, contact, "out", msg, "flow")
    except ig.IGError as e:
        log.info("cargo confirm %s: %s", contact.id, e)
    return result


def pending(db: Session, account: IGAccount) -> list[dict]:
    rows = db.scalars(select(Contact).where(Contact.account_id == account.id,
                                            Contact.fields_json.like('%"cargo_pending": "%')).limit(50)).all()
    out = []
    for c in rows:
        code = c.fields["cargo_pending"]
        owner = contact_by_code(db, account.id, code)
        out.append({"id": c.id, "name": c.name or (f"@{c.username}" if c.username else ""), "phone": c.fields.get("phone") or "",
                    "channel": c.channel, "code": code, "owner": (owner.name if owner else "") or ""})
    return out


def assign_code(db: Session, account: IGAccount, contact: Contact) -> str:
    code = str(contact.fields.get("cargo_code") or "") or link_by_phone(db, account, contact)
    if code:
        return code
    if contact.fields.get("cargo_pending"):
        return ""  # eski mijoz kodi menejer tasdig'ini kutmoqda — yangi kod berilmaydi
    s = settings(account)
    n = int(s.get("next") or 1001)
    while contact_by_code(db, account.id, f"{s['prefix']}-{n}"):
        n += 1
    code = f"{s['prefix']}-{n}"
    s["next"] = n + 1
    account.cargo_json = json.dumps(s, ensure_ascii=False)
    fields = contact.fields
    fields["cargo_code"] = code
    contact.fields = fields
    db.commit()
    return code


# ---------------------------------------------------------------- AI: kalkulyator va manzil

def ai_block(account: IGAccount) -> str:
    s = settings(account)
    if not s.get("enabled"):
        return ""
    rows = "\n".join(f"- id \"{x['id']}\": {x['name']} — {fmt(x['per_kg'])} {s['currency']}/kg"
                     + (f", min {fmt(x['min_kg'])} kg" if x.get("min_kg") else "") + (f", {x['days']} days" if x.get("days") else "")
                     for x in s["tariffs"]) or "(no tariffs yet — say a colleague will tell the price)"
    return (f"\n\nThis business is a cargo company (China → {s['city']}). Delivery tariffs:\n{rows}\n"
            "- When the customer gives a weight, NEVER calculate yourself: add the tag [[calc:<tariff id>:<kg>]] "
            "(e.g. [[calc:t1:5]]) — the exact price is inserted automatically. If the delivery type is unclear, ask.\n"
            "- When they ask how to order, the China warehouse address or their client code, add [[cargo_address]] — "
            "their personal code and the address are inserted automatically. Registration: if the customer's name or "
            "phone is not in «Known customer details», FIRST ask for them in one short message (no tag); after they "
            "send them, add [[cargo_address]].\n"
            "- An existing customer who already has a code but it's not in «Known customer details»: ask for the phone "
            "number they registered with — the system finds the code automatically. If «Known customer details» says "
            "the code is awaiting confirmation, just say a manager will confirm it shortly (no tag). Never reveal or "
            "confirm another person's code or parcels.\n"
            "- If they ask where their parcel is: ask for the track number or client code (the system answers by itself).")


def calc(s: dict, tariff_id: str, kg: float, lang: str | None) -> str:
    x = next((x for x in s["tariffs"] if x["id"] == tariff_id), None)
    if not x or kg <= 0:
        return ""
    w = max(kg, x.get("min_kg") or 0)
    days = f" · {x['days']} {t('days', lang)}" if x.get("days") else ""
    return f"💰 {x['name']}: {fmt(w)} {t('kg', lang)} × {fmt(x['per_kg'])} {s['currency']} = {fmt(w * x['per_kg'])} {s['currency']}{days}"


def render(db: Session, account: IGAccount, contact: Contact | None, text: str, lang: str | None) -> str:
    """AI javobidagi kargo teglarini haqiqiy hisob va manzil bilan almashtiradi."""
    if "[[" not in text:
        return text
    s = settings(account)
    text = CALC_TAG.sub(lambda m: "\n" + calc(s, m.group(1), num(m.group(2)) or 0, lang) + "\n", text)
    if ADDR_TAG.search(text) and contact is not None and not contact.fields.get("cargo_code") \
            and not contact.fields.get("phone"):
        # ro'yxatdan o'tish: kod berishdan oldin ism va telefon kerak
        text = ADDR_TAG.sub("", text).strip() + "\n\n" + t("need_reg", lang)
    if ADDR_TAG.search(text):
        new = contact is not None and not contact.fields.get("cargo_code")
        if new and link_by_phone(db, account, contact):
            new = False  # eski mijoz telefon bo'yicha topildi — eski kodi qaytadi, "yangi mijoz" emas
        if new and contact.fields.get("cargo_pending"):
            text = ADDR_TAG.sub("", text).strip() + "\n\n" + t("pending", lang)
            return re.sub(r"\n{3,}", "\n\n", text).strip()
        code = assign_code(db, account, contact) if contact is not None else f"{s['prefix']}-XXXX"
        if new and contact.fields.get("cargo_code"):
            from .engine import contact_card, notify_telegram
            notify_telegram(db, account, contact_card(contact, f"🆕 {t('new_client', None)}: {code}"), contact)
        block = address_block(s, code, lang)
        if contact is not None and not new:  # allaqachon ro'yxatdan o'tgan — yangi kod emas, eskisi
            block = f"\n{t('already', lang, code=code)}\n{block}"
        text = ADDR_TAG.sub(lambda m: block, text, count=1)
        text = ADDR_TAG.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---------------------------------------------------------------- "Yukim qayerda?"

def _line(s: dict, p: CargoParcel, lang: str | None, show_code: bool = True) -> str:
    w = f" · {fmt(p.weight)} {t('kg', lang)}" if p.weight else ""
    batch = f" · {t('batch', lang)} {p.batch}" if p.batch else ""
    when = f" · {p.status_at:%d.%m}" if p.status_at else ""
    code = f"\n🔑 {p.client_code}" if p.client_code and show_code else ""
    return f"📦 {p.track}{w}\n{status_text(s, p.status, lang)}{when}{batch}{code}"


def lookup(db: Session, account: IGAccount, text: str, lang: str | None, contact: Contact | None = None) -> str | None:
    """Mijoz xabaridagi trek yoki kod bo'yicha javob; mos narsa bo'lmasa — None (AI javob beradi).
    contact berilsa: kod bo'yicha faqat o'zining kodi (begona kodni yozib, boshqaning posilkalarini ko'rib bo'lmaydi)."""
    s = settings(account)
    if not s.get("enabled"):
        return None
    tokens = {x.upper() for x in TOKEN.findall(text or "")}
    if not tokens:
        return None
    code_re = re.compile(rf"^{re.escape(s['prefix'])}-?\d{{2,8}}$")
    codes = {c if "-" in c else f"{s['prefix']}-{c[len(s['prefix']):]}" for c in tokens if code_re.match(c)}
    tracks = tokens - {c for c in tokens if code_re.match(c)}
    mine = str(contact.fields.get("cargo_code") or "") if contact is not None else None
    foreign = {c for c in codes if c != mine} if mine is not None else set()
    codes -= foreign
    found = []
    if tracks:
        found += db.scalars(select(CargoParcel).where(CargoParcel.account_id == account.id,
                                                      CargoParcel.track.in_(tracks))).all()
    if codes:
        found += db.scalars(select(CargoParcel).where(CargoParcel.account_id == account.id,
                                                      CargoParcel.client_code.in_(codes))
                            .order_by(CargoParcel.id.desc()).limit(15)).all()
    if found:
        seen, lines = set(), []
        for p in found:
            if p.id not in seen:
                seen.add(p.id)
                lines.append(_line(s, p, lang, mine is None or p.client_code == mine))
        return "\n\n".join(lines[:15])
    if foreign:
        return t("not_yours", lang)
    # topilmadi: faqat trekga o'xshasa javob beramiz (harf + kamida 5 raqam) yoki kod bo'lsa
    q = next(iter(codes), None) or next((x for x in tracks if len(x) >= 10 and re.search(r"[A-Z]", x)
                                         and len(re.sub(r"\D", "", x)) >= 5), None)
    return t("not_found", lang, q=q) if q else None


def is_track(db: Session, account: IGAccount, value: str) -> bool:
    """Bu qiymat shu akkauntdagi posilka trek raqamimi (telefon deb saqlanmasligi uchun)."""
    v = re.sub(r"\s+", "", str(value or "")).upper()
    if not v or not account.cargo_json:
        return False
    return db.scalar(select(CargoParcel.id).where(CargoParcel.account_id == account.id, CargoParcel.track == v)
                     .limit(1)) is not None


# ---------------------------------------------------------------- import

def read_table(data: bytes, filename: str) -> list[list[str]]:
    """Excel (.xlsx) yoki CSV -> qatorlar (birinchisi sarlavha). Xato bo'lsa ValueError."""
    if filename.lower().endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
        from openpyxl import load_workbook
        try:
            ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
            rows = [["" if v is None else (f"{v:g}" if isinstance(v, float) else str(v)).strip() for v in r]
                    for r in ws.iter_rows(values_only=True)]
        except Exception as e:  # noqa: BLE001
            raise ValueError("bad_file") from e
    else:
        text = data.decode("utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    rows = [r for r in rows if any(r)]
    if not rows:
        raise ValueError("bad_file")
    return rows[:20001]


GUESS = {"track": ("трек", "track", "tracking", "快递单号", "单号", "运单"),
         "code": ("код", "code", "клиент", "client", "唛头", "客户", "kod"),
         "weight": ("вес", "weight", "kg", "кг", "重量"),
         "name": ("фио", "имя", "name", "ism", "ном", "姓名"),
         "phone": ("тел", "phone", "номер", "telefon", "рақам", "raqam", "电话")}


def guess(header: list[str], keys: tuple = ("track", "code", "weight")) -> dict:
    out = {}
    for key, words in ((k, GUESS[k]) for k in keys):
        for i, h in enumerate(header):
            if i not in out.values() and any(w in h.lower() for w in words):
                out[key] = i
                break
    return out


TRACK_RE = re.compile(r"[A-Z0-9][A-Z0-9-]{4,63}")


def looks_like_tracks(rows: list[list[str]], i: int | None) -> bool:
    """Tanlangan ustunda trek raqamlari bormi (kamida yarmi: lotin harf/raqam, 8+ belgi, raqamli)."""
    vals = [re.sub(r"\s+", "", r[i]).upper() for r in rows[1:51] if i is not None and i < len(r) and r[i].strip()]
    good = [v for v in vals if TRACK_RE.fullmatch(v) and len(v) >= 8 and re.search(r"\d{4}", v)]
    return bool(vals) and len(good) * 2 >= len(vals)


def import_rows(db: Session, account: IGAccount, rows: list[list[str]], mapping: dict, batch: str, status: str) -> dict:
    ti, ci, wi = mapping.get("track"), mapping.get("code"), mapping.get("weight")
    existing = {p.track: p for p in db.scalars(select(CargoParcel).where(CargoParcel.account_id == account.id))}
    created = updated = skipped = 0
    cell = lambda r, i: r[i].strip() if i is not None and 0 <= i < len(r) else ""  # noqa: E731
    now = utcnow()
    for r in rows[1:]:
        track = re.sub(r"\s+", "", cell(r, ti)).upper()[:64]
        if len(track) < 5 or not TRACK_RE.fullmatch(track):  # ism, telefon va h.k. trek emas
            skipped += 1
            continue
        code = norm_code(account, cell(r, ci))
        weight = num(cell(r, wi)) if wi is not None else None
        p = existing.get(track)
        if p is None:
            p = CargoParcel(account_id=account.id, track=track)
            db.add(p)
            existing[track] = p
            created += 1
        else:
            updated += 1
        if code:
            p.client_code = code
        if weight:
            p.weight = weight
        if batch:
            p.batch = batch
        if p.status != status:
            p.status, p.status_at = status, now
    db.commit()
    return {"created": created, "updated": updated, "skipped": skipped}


def import_clients(db: Session, account: IGAccount, rows: list[list[str]], mapping: dict) -> dict:
    """Eski mijozlar (kod, ism, telefon): bor kod — yangilanadi, yo'q — qo'lda kiritilgan kontakt sifatida qo'shiladi."""
    import secrets as _secrets
    ci, ni, pi = mapping.get("code"), mapping.get("name"), mapping.get("phone")
    cell = lambda r, i: r[i].strip() if i is not None and 0 <= i < len(r) else ""  # noqa: E731
    by_code = {c.fields.get("cargo_code"): c for c in _coded(db, account.id)}
    created = updated = skipped = 0
    s = settings(account)
    top = int(s.get("next") or 1001)
    for r in rows[1:]:
        code = norm_code(account, cell(r, ci))
        if not code:
            skipped += 1
            continue
        name, phone = cell(r, ni)[:120], cell(r, pi)[:40]
        c = by_code.get(code)
        if c is None:
            c = Contact(account_id=account.id, igsid=f"manual:{_secrets.token_hex(8)}", name=name)
            db.add(c)
            by_code[code] = c
            created += 1
        else:
            updated += 1
        fields = c.fields
        fields["cargo_code"] = code
        if phone and not fields.get("phone"):  # mavjud (chatdagi) mijozning telefonini almashtirmaymiz
            fields["phone"] = phone
        if name:
            fields.setdefault("name", name)
            c.name = c.name or name
        c.fields = fields
        m = re.fullmatch(rf"{re.escape(s['prefix'])}-(\d+)", code)
        if m:
            top = max(top, int(m.group(1)) + 1)  # yangi kodlar eski kodlar bilan to'qnashmasin
    s["next"] = top
    account.cargo_json = json.dumps(s, ensure_ascii=False)
    db.commit()
    return {"created": created, "updated": updated, "skipped": skipped}


def clients(db: Session, account: IGAccount, q: str = "", offset: int = 0, limit: int = 50) -> dict:
    rows = sorted(_coded(db, account.id), key=lambda c: c.id, reverse=True)
    if q.strip():
        ql, key = q.strip().lower(), phone_key(q)
        rows = [c for c in rows if ql in (c.name or "").lower() or ql in str(c.fields.get("cargo_code", "")).lower()
                or (key and phone_key(c.fields.get("phone") or "") == key) or ql in (c.username or "").lower()]
    page = rows[max(0, offset):max(0, offset) + max(1, min(limit, 100))]
    codes = [c.fields["cargo_code"] for c in page]
    counts: dict = defaultdict(lambda: {"total": 0, "arrived": 0})
    if codes:
        from sqlalchemy import func
        for code, status, n in db.execute(select(CargoParcel.client_code, CargoParcel.status, func.count(CargoParcel.id))
                                          .where(CargoParcel.account_id == account.id, CargoParcel.client_code.in_(codes))
                                          .group_by(CargoParcel.client_code, CargoParcel.status)):
            counts[code]["total"] += n
            if status == "arrived":
                counts[code]["arrived"] += n
    return {"total": len(rows), "items": [{
        "id": c.id, "code": c.fields["cargo_code"], "name": c.name or (f"@{c.username}" if c.username else ""),
        "phone": c.fields.get("phone") or "", "channel": c.channel, **counts[c.fields["cargo_code"]]} for c in page]}


# ---------------------------------------------------------------- statuslar va xabarlar

def set_status(db: Session, account: IGAccount, parcels: list[CargoParcel], status: str) -> list[int]:
    now = utcnow()
    changed = []
    for p in parcels:
        if p.status != status:
            p.status, p.status_at = status, now
            changed.append(p.id)
    db.commit()
    return changed


def notify_async(account_id: int, parcel_ids: list[int]) -> None:
    if parcel_ids:
        threading.Thread(target=notify, args=(account_id, parcel_ids), daemon=True).start()


def notify(account_id: int, parcel_ids: list[int]) -> dict:
    """Statusi o'zgargan posilkalar egalariga (kod bo'yicha) bitta umumlashtirilgan xabar."""
    from . import channels, instagram as ig
    from .db import SessionLocal
    from .engine import contact_lang, log_event, record_message
    sent = skipped = 0
    with SessionLocal() as db:
        account = db.get(IGAccount, account_id)
        if not account:
            return {"sent": 0, "skipped": 0}
        s = settings(account)
        groups: dict[tuple, list] = defaultdict(list)
        for p in db.scalars(select(CargoParcel).where(CargoParcel.id.in_(parcel_ids))):
            if p.client_code and p.notified != p.status:
                groups[(p.client_code, p.status)].append(p)
        for (code, status), items in groups.items():
            contact = contact_by_code(db, account.id, code)
            if not contact or not contact.can_message():
                skipped += 1
                continue
            lang = contact_lang(db, contact)
            kg = sum(p.weight or 0 for p in items)
            lines = [t("update", lang, status=status_text(s, status, lang)), ""]
            lines += [f"• {p.track}" + (f" — {fmt(p.weight)} {t('kg', lang)}" if p.weight else "") for p in items[:20]]
            if len(items) > 1:
                lines += ["", t("total", lang, n=len(items), kg=fmt(kg))]
            text = "\n".join(lines)
            try:
                channels.send(db, account, contact, {"text": text[:1000]})
            except ig.IGError as e:
                log.info("cargo notify %s: %s", code, e)
                skipped += 1
                continue
            for p in items:
                p.notified = status
            db.commit()
            log_event(db, account, contact, "dm_reply", "", text[:200])
            record_message(db, account.id, contact, "out", text, "flow")
            sent += 1
    return {"sent": sent, "skipped": skipped}


def parcel_json(p: CargoParcel, owner: dict | None = None) -> dict:
    return {"id": p.id, "track": p.track, "code": p.client_code, "weight": p.weight, "batch": p.batch,
            "status": p.status, "status_at": p.status_at.isoformat() + "Z" if p.status_at else None,
            "notified": p.notified == p.status, "contact": owner}
